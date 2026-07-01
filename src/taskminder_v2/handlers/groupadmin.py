from __future__ import annotations

import logging

from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from ..db import get_session
from ..keyboards import (
    build_confirm_keyboard,
    build_group_select_keyboard,
    build_member_manage_keyboard,
    build_reminder_preset_keyboard,
    build_task_panel,
)
from ..models import UserRole
from ..renderers import render_task_list_private
from ..services import (
    add_member,
    close_task,
    delete_task,
    find_group_by_name,
    get_admin_groups,
    get_group_by_id,
    get_task,
    get_user_by_telegram_id,
    list_group_tasks,
    list_groups,
    list_members,
    list_users,
    remove_member,
    set_task_reminder_config,
)
from ._common import private_only, require_group_admin

logger = logging.getLogger(__name__)


# ── /tasks ────────────────────────────────────────────────────────────────────

@private_only
@require_group_admin
async def cmd_tasks(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    tg = update.effective_user
    with get_session() as s:
        user = get_user_by_telegram_id(s, tg.id)
        if user.role == UserRole.SUPER_ADMIN:
            groups = list_groups(s)
        else:
            groups = get_admin_groups(s, user.id)

        texts = []
        for group in groups:
            tasks = list_group_tasks(s, group.id)
            texts.append(render_task_list_private(tasks, title=group.name))

    await update.message.reply_text("\n\n".join(texts) or "_Sin tareas._", parse_mode=ParseMode.MARKDOWN)


# ── /closetask ────────────────────────────────────────────────────────────────

@private_only
@require_group_admin
async def cmd_closetask(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not context.args:
        await update.message.reply_text("Uso: `/closetask <task_id>`", parse_mode=ParseMode.MARKDOWN)
        return
    try:
        task_id = int(context.args[0])
    except ValueError:
        await update.message.reply_text("ID inválido.")
        return

    with get_session() as s:
        task = get_task(s, task_id)
        if not task:
            await update.message.reply_text("Tarea no encontrada.")
            return

        pending = [a for a in task.assignments if not a.completed_at]
        group_id = task.group_id

    if pending:
        pending_names = ", ".join(
            f"@{a.user.username}" if a.user.username else a.user.name for a in pending
        )
        await update.message.reply_text(
            f"⚠️ Hay asignados que aún no han marcado la tarea:\n{pending_names}\n\n"
            f"¿Cerrar igualmente?",
            reply_markup=build_confirm_keyboard(f"forceclose:{task_id}"),
        )
        return

    with get_session() as s:
        close_task(s, task_id)

    await update.message.reply_text(f"Tarea #{task_id} cerrada.")
    from .group import refresh_pinned_message
    await refresh_pinned_message(context, group_id)


async def handle_forceclose_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    task_id = int(query.data.split(":")[1])
    with get_session() as s:
        task = get_task(s, task_id)
        group_id = task.group_id if task else None
        close_task(s, task_id)
    await query.edit_message_text(f"Tarea #{task_id} cerrada forzosamente.")
    if group_id:
        from .group import refresh_pinned_message
        await refresh_pinned_message(context, group_id)


async def handle_deltask_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    task_id = int(query.data.split(":")[1])
    with get_session() as s:
        task = get_task(s, task_id)
        group_id = task.group_id if task else None
        delete_task(s, task_id)
    await query.edit_message_text(f"Tarea #{task_id} eliminada.")
    if group_id:
        from .group import refresh_pinned_message
        await refresh_pinned_message(context, group_id)


# ── /members ──────────────────────────────────────────────────────────────────

def _resolve_group(session, name: str):
    """Find group by name; return (group, error_str)."""
    group = find_group_by_name(session, name)
    if not group:
        return None, f"Grupo *{name}* no encontrado (o hay varios con ese prefijo, sé más específico)."
    return group, None


@private_only
@require_group_admin
async def cmd_members(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    args = context.args
    if not args:
        await update.message.reply_text(
            "Uso:\n"
            "`/members list <nombre grupo>` — ver miembros\n"
            "`/members add <nombre grupo> <telegram_id>` — añadir\n"
            "`/members remove <nombre grupo> <telegram_id>` — quitar",
            parse_mode=ParseMode.MARKDOWN,
        )
        return

    action = args[0].lower()

    if action == "list":
        # /members list <nombre grupo>
        if len(args) < 2:
            await update.message.reply_text("Uso: `/members list <nombre grupo>`", parse_mode=ParseMode.MARKDOWN)
            return
        group_name = " ".join(args[1:])
        with get_session() as s:
            group, err = _resolve_group(s, group_name)
            if err:
                await update.message.reply_text(err, parse_mode=ParseMode.MARKDOWN)
                return
            members = list_members(s, group.id)
            gname = group.name
        if not members:
            await update.message.reply_text(f"El grupo *{gname}* no tiene miembros.", parse_mode=ParseMode.MARKDOWN)
            return
        lines = [f"*Miembros de {gname}:*"]
        for m in members:
            tag = " _(admin)_" if m.is_group_admin else ""
            handle = f"@{m.user.username}" if m.user.username else m.user.name
            lines.append(f"• {handle}{tag} (`{m.user.telegram_id}`)")
        await update.message.reply_text("\n".join(lines), parse_mode=ParseMode.MARKDOWN)

    elif action in ("add", "remove"):
        # /members add <nombre grupo> <telegram_id>
        # last arg is always numeric telegram_id; rest (after action) is group name
        if len(args) < 3:
            await update.message.reply_text(
                f"Uso: `/members {action} <nombre grupo> <telegram_id>`",
                parse_mode=ParseMode.MARKDOWN,
            )
            return
        try:
            tid = int(args[-1])
        except ValueError:
            await update.message.reply_text("El último argumento debe ser el telegram_id numérico.")
            return
        group_name = " ".join(args[1:-1])
        with get_session() as s:
            group, err = _resolve_group(s, group_name)
            if err:
                await update.message.reply_text(err, parse_mode=ParseMode.MARKDOWN)
                return
            target = get_user_by_telegram_id(s, tid)
            if not target:
                await update.message.reply_text("Usuario no encontrado en el sistema.")
                return
            gname = group.name
            if action == "add":
                add_member(s, group.id, target.id)
                await update.message.reply_text(
                    f"Usuario `{tid}` añadido al grupo *{gname}*.", parse_mode=ParseMode.MARKDOWN
                )
            else:
                ok = remove_member(s, group.id, target.id)
                if ok:
                    await update.message.reply_text(
                        f"Usuario `{tid}` eliminado del grupo *{gname}*.", parse_mode=ParseMode.MARKDOWN
                    )
                else:
                    await update.message.reply_text("El usuario no era miembro de ese grupo.")
    else:
        await update.message.reply_text("Acción desconocida. Usa `list`, `add` o `remove`.", parse_mode=ParseMode.MARKDOWN)


# ── /settaskreminder ──────────────────────────────────────────────────────────

@private_only
@require_group_admin
async def cmd_settaskreminder(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Usage: /settaskreminder <task_id> <lead> <count>
    lead: hours before due date to start (e.g. 12h, 2d, 48)
    count: total number of reminders, evenly spaced
    """
    args = context.args
    if len(args) < 3:
        await update.message.reply_text(
            "Uso: `/settaskreminder <task_id> <lead> <cantidad>`\n\n"
            "`lead` — tiempo antes del vencimiento: `12h`, `2d`, `48` (horas)\n"
            "`cantidad` — nº de recordatorios equiespaciados\n\n"
            "Ejemplo: `/settaskreminder 5 2d 3` → 3 recordatorios, el primero 48h antes, "
            "el último 16h antes.",
            parse_mode=ParseMode.MARKDOWN,
        )
        return

    try:
        task_id = int(args[0])
    except ValueError:
        await update.message.reply_text("ID de tarea inválido.")
        return

    lead_str = args[1].lower()
    try:
        if lead_str.endswith("d"):
            lead_hours = int(lead_str[:-1]) * 24
        elif lead_str.endswith("h"):
            lead_hours = int(lead_str[:-1])
        else:
            lead_hours = int(lead_str)
        if lead_hours < 1:
            raise ValueError
    except ValueError:
        await update.message.reply_text(
            "Formato de lead inválido. Usa p.ej. `12h`, `2d` o `48`.",
            parse_mode=ParseMode.MARKDOWN,
        )
        return

    try:
        count = int(args[2])
        if count < 1:
            raise ValueError
    except ValueError:
        await update.message.reply_text("La cantidad debe ser un entero positivo.")
        return

    with get_session() as s:
        task = set_task_reminder_config(s, task_id, lead_hours, count)
        if not task:
            await update.message.reply_text("Tarea no encontrada.")
            return
        title = task.title

    interval = lead_hours / count
    await update.message.reply_text(
        f"✅ Recordatorios de *{title}* configurados:\n"
        f"• {count} recordatorio(s), intervalo de {interval:.0f}h\n"
        f"• Primer recordatorio: {lead_hours}h antes del vencimiento",
        parse_mode=ParseMode.MARKDOWN,
    )


# ── Button-driven task management ─────────────────────────────────────────────

def _task_detail(task) -> str:
    from ..renderers import _fmt_date, _is_overdue
    lines = [f"*#{task.id} · {task.title}*"]
    if task.description:
        lines.append(task.description)
    if task.due_date:
        warn = " ⚠️" if _is_overdue(task.due_date) else ""
        lines.append(f"📅 {_fmt_date(task.due_date)}{warn}")
    if task.reminder_total:
        lines.append(f"⏰ {task.reminders_sent}/{task.reminder_total} avisos enviados")
    else:
        lines.append("🔕 Sin recordatorios")
    if task.assignments:
        lines.append("")
        for a in task.assignments:
            tick = "✅" if a.completed_at else "⬜"
            handle = f"@{a.user.username}" if a.user.username else a.user.name
            lines.append(f"{tick} {handle}")
    return "\n".join(lines)


async def handle_tsel_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    task_id = int(query.data.split(":")[1])
    with get_session() as s:
        task = get_task(s, task_id)
        if not task:
            await query.edit_message_text("Tarea no encontrada.")
            return
        text = _task_detail(task)
    await query.edit_message_text(
        text, reply_markup=build_task_panel(task_id), parse_mode=ParseMode.MARKDOWN
    )


async def handle_close_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer("Tarea cerrada.")
    task_id = int(query.data.split(":")[1])
    with get_session() as s:
        task = get_task(s, task_id)
        group_id = task.group_id if task else None
        close_task(s, task_id)
    await query.edit_message_text(f"🔒 Tarea #{task_id} cerrada.")
    if group_id:
        from .group import refresh_pinned_message
        await refresh_pinned_message(context, group_id)


async def handle_trem_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """trem:<id> opens presets; trem:<id>:custom points to the command."""
    query = update.callback_query
    parts = query.data.split(":")
    task_id = int(parts[1])
    if len(parts) == 3 and parts[2] == "custom":
        await query.answer(
            f"Usa /settaskreminder {task_id} <lead> <cantidad> para un valor personalizado.",
            show_alert=True,
        )
        return
    await query.answer()
    await query.edit_message_text(
        "Elige la pauta de recordatorios:",
        reply_markup=build_reminder_preset_keyboard("tremset", task_id),
    )


async def handle_tremset_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    _, tid_str, lead_str, count_str = query.data.split(":")
    task_id, lead, count = int(tid_str), int(lead_str), int(count_str)
    with get_session() as s:
        task = set_task_reminder_config(s, task_id, lead, count)
        title = task.title if task else "?"
    if count == 0:
        await query.answer("🔕 Sin recordatorios.")
        msg = f"🔕 *{title}*: recordatorios desactivados."
    else:
        await query.answer("⏰ Recordatorios configurados.")
        msg = f"⏰ *{title}*: {count} aviso(s), el primero {lead}h antes del vencimiento."
    await query.edit_message_text(msg, reply_markup=build_task_panel(task_id), parse_mode=ParseMode.MARKDOWN)


async def handle_memrm_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer("Miembro eliminado.")
    _, gid_str, uid_str = query.data.split(":")
    group_id, user_id = int(gid_str), int(uid_str)
    with get_session() as s:
        remove_member(s, group_id, user_id)
        group = get_group_by_id(s, group_id)
        members = list_members(s, group_id)
        gname = group.name if group else "?"
    if not members:
        await query.edit_message_text(f"El grupo *{gname}* ya no tiene miembros.", parse_mode=ParseMode.MARKDOWN)
        return
    await query.edit_message_text(
        f"*Miembros de {gname}* — pulsa para quitar:",
        reply_markup=build_member_manage_keyboard(members, group_id),
        parse_mode=ParseMode.MARKDOWN,
    )
