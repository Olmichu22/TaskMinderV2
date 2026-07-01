from __future__ import annotations

import logging
from datetime import datetime, timedelta

from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import ContextTypes, ConversationHandler

from ..db import get_session
from ..keyboards import (
    build_assignee_keyboard,
    build_confirm_keyboard,
    build_date_preset_keyboard,
    build_group_pick_keyboard,
    build_group_select_keyboard,
    build_pending_users_keyboard,
    build_reminder_mode_keyboard,
    build_reminder_preset_keyboard,
    build_superadmin_panel,
)
from ..models import ReminderMode, UserRole
from ..renderers import render_group_list, render_task_list_private, render_user_list
from ..services import (
    add_member,
    approve_user,
    create_group,
    create_task,
    get_admin_groups,
    get_group_by_id,
    get_user_by_telegram_id,
    link_group_chat,
    list_groups,
    list_members,
    list_pending_users,
    find_group_by_name,
    list_user_tasks,
    list_users,
    set_group_admin,
    set_reminder_mode,
    set_task_reminder_config,
    set_user_role,
    suspend_user,
)
from ._common import private_only, require_superadmin

logger = logging.getLogger(__name__)

# ConversationHandler states for /newtask
(
    NT_GROUP,
    NT_TITLE,
    NT_DESC,
    NT_DATE,
    NT_ASSIGNEES,
    NT_REMINDER,
) = range(6)

# ConversationHandler states for /groupadmin
(GA_GROUP, GA_USER, GA_ACTION) = range(3)


# ── /groups ───────────────────────────────────────────────────────────────────

@private_only
@require_superadmin
async def cmd_groups(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    with get_session() as s:
        groups = list_groups(s)
    text = "*Grupos registrados*\n\n" + render_group_list(groups)
    await update.message.reply_text(text, parse_mode=ParseMode.MARKDOWN)


# ── /registergroup ────────────────────────────────────────────────────────────

@private_only
@require_superadmin
async def cmd_registergroup(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    args = context.args
    if len(args) < 2:
        await update.message.reply_text(
            "Uso: `/registergroup <chat_id> <nombre>`\n"
            "El chat\\_id es el ID numérico del grupo de Telegram (negativo).",
            parse_mode=ParseMode.MARKDOWN,
        )
        return
    try:
        chat_id = int(args[0])
    except ValueError:
        await update.message.reply_text("El chat\\_id debe ser un número.", parse_mode=ParseMode.MARKDOWN)
        return
    name = " ".join(args[1:])
    with get_session() as s:
        group = create_group(s, name=name, telegram_chat_id=chat_id)
        gid = group.id
    await update.message.reply_text(
        f"Grupo *{name}* registrado (id interno: `{gid}`).\n"
        f"Vinculado al chat `{chat_id}`.",
        parse_mode=ParseMode.MARKDOWN,
    )
    from .group import post_register_message
    try:
        await post_register_message(context, chat_id, gid, name)
    except Exception as e:
        logger.warning("Could not post register message to chat %s: %s", chat_id, e)
        await update.message.reply_text(
            "⚠️ No pude publicar el botón de registro en el grupo. "
            "Asegúrate de que el bot está dentro del grupo y vuelve a intentarlo con "
            "el botón *Reenviar registro* del panel.",
            parse_mode=ParseMode.MARKDOWN,
        )


# ── /linkgroup ────────────────────────────────────────────────────────────────

@private_only
@require_superadmin
async def cmd_linkgroup(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Link an existing group (created by migration) to a Telegram chat_id.
    Usage: /linkgroup <telegram_chat_id> <nombre grupo>
    """
    args = context.args
    if len(args) < 2:
        await update.message.reply_text(
            "Uso: `/linkgroup <telegram_chat_id> <nombre grupo>`\n"
            "El chat\\_id es el número negativo del grupo de Telegram.",
            parse_mode=ParseMode.MARKDOWN,
        )
        return
    try:
        chat_id = int(args[0])
    except ValueError:
        await update.message.reply_text("El primer argumento debe ser el chat\\_id numérico.", parse_mode=ParseMode.MARKDOWN)
        return
    group_name = " ".join(args[1:])
    with get_session() as s:
        group = find_group_by_name(s, group_name)
        if not group:
            await update.message.reply_text(
                f"Grupo *{group_name}* no encontrado.", parse_mode=ParseMode.MARKDOWN
            )
            return
        link_group_chat(s, group.id, chat_id)
        name = group.name
    await update.message.reply_text(
        f"Grupo *{name}* vinculado al chat `{chat_id}`.", parse_mode=ParseMode.MARKDOWN
    )


# ── /newtask conversation ─────────────────────────────────────────────────────

async def newtask_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Entry point for /newtask (message) and the 'Nueva tarea' button (menu:newtask)."""
    if update.callback_query:
        await update.callback_query.answer()
    if update.effective_chat.type != "private":
        await update.effective_message.reply_text("Crea tareas en el chat privado con el bot.")
        return ConversationHandler.END

    tg = update.effective_user
    reply = update.effective_message.reply_text
    with get_session() as s:
        user = get_user_by_telegram_id(s, tg.id)
        if not user:
            await reply("No estás registrado.")
            return ConversationHandler.END
        if user.role == UserRole.SUPER_ADMIN:
            groups = list_groups(s)
        else:
            groups = get_admin_groups(s, user.id)

    if not groups:
        await reply("No hay grupos disponibles.")
        return ConversationHandler.END

    context.user_data["newtask"] = {}
    context.user_data["newtask"]["available_groups"] = {g.id: g for g in groups}

    await reply(
        "¿En qué grupo es la tarea?",
        reply_markup=build_group_select_keyboard(groups),
    )
    return NT_GROUP


async def newtask_group(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    group_id = int(query.data.split(":")[1])
    context.user_data["newtask"]["group_id"] = group_id
    with get_session() as s:
        group = get_group_by_id(s, group_id)
        name = group.name if group else "?"
    await query.edit_message_text(f"Grupo: *{name}*\n\nEscribe el *título* de la tarea:", parse_mode=ParseMode.MARKDOWN)
    return NT_TITLE


async def newtask_title(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data["newtask"]["title"] = update.message.text.strip()
    await update.message.reply_text(
        "Descripción (o escribe `-` para omitir):"
    )
    return NT_DESC


async def newtask_desc(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    text = update.message.text.strip()
    context.user_data["newtask"]["description"] = None if text == "-" else text
    await update.message.reply_text(
        "¿Fecha límite?", reply_markup=build_date_preset_keyboard()
    )
    return NT_DATE


async def _newtask_to_assignees(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Load members and show the assignee picker. Shared by date preset/text paths."""
    group_id = context.user_data["newtask"]["group_id"]
    with get_session() as s:
        members = list_members(s, group_id)

    if not members:
        await update.effective_message.reply_text(
            "El grupo no tiene miembros. Pide a la gente que pulse *Registrarme* en el grupo.",
            parse_mode=ParseMode.MARKDOWN,
        )
        return ConversationHandler.END

    context.user_data["newtask"]["members"] = members
    context.user_data["newtask"]["selected_assignees"] = set()

    await update.effective_message.reply_text(
        "Selecciona los asignados (puedes elegir varios):",
        reply_markup=build_assignee_keyboard(members, set()),
    )
    return NT_ASSIGNEES


async def newtask_date_preset(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    preset = query.data.split(":")[1]
    if preset == "custom":
        await query.edit_message_text("Escribe la fecha en formato DD/MM/AAAA:")
        return NT_DATE

    today = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    due_date = {
        "today": today,
        "tomorrow": today + timedelta(days=1),
        "week": today + timedelta(days=7),
        "none": None,
    }.get(preset)
    context.user_data["newtask"]["due_date"] = due_date
    await query.edit_message_reply_markup(reply_markup=None)
    return await _newtask_to_assignees(update, context)


async def newtask_date_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Custom date typed by the user (fallback / 'Otra fecha')."""
    text = update.message.text.strip()
    try:
        due_date = datetime.strptime(text, "%d/%m/%Y")
    except ValueError:
        await update.message.reply_text("Formato inválido. Usa `DD/MM/AAAA`:", parse_mode=ParseMode.MARKDOWN)
        return NT_DATE
    context.user_data["newtask"]["due_date"] = due_date
    return await _newtask_to_assignees(update, context)


async def newtask_assignees(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()

    if query.data == "asgn:confirm":
        selected = context.user_data["newtask"]["selected_assignees"]
        if not selected:
            await query.answer("Selecciona al menos un asignado.", show_alert=True)
            return NT_ASSIGNEES
        await query.edit_message_text(
            "¿Quieres recordatorios para esta tarea?",
            reply_markup=build_reminder_preset_keyboard("nrem"),
        )
        return NT_REMINDER

    if query.data == "cancel":
        await query.edit_message_text("Cancelado.")
        return ConversationHandler.END

    uid = int(query.data.split(":")[1])
    selected: set[int] = context.user_data["newtask"]["selected_assignees"]
    if uid in selected:
        selected.discard(uid)
    else:
        selected.add(uid)

    members = context.user_data["newtask"]["members"]
    await query.edit_message_reply_markup(
        reply_markup=build_assignee_keyboard(members, selected)
    )
    return NT_ASSIGNEES


async def _finalize_newtask(
    update: Update, context: ContextTypes.DEFAULT_TYPE, lead: int, count: int
) -> int:
    data = context.user_data["newtask"]
    tg = update.effective_user
    with get_session() as s:
        user = get_user_by_telegram_id(s, tg.id)
        task = create_task(
            s,
            group_id=data["group_id"],
            created_by=user.id,
            title=data["title"],
            description=data.get("description"),
            due_date=data.get("due_date"),
            assignee_ids=list(data["selected_assignees"]),
        )
        task_id = task.id
        set_task_reminder_config(s, task_id, lead, count)
        group_id = data["group_id"]

    rem_note = "🔕 sin recordatorios" if count == 0 else f"⏰ {count} aviso(s), {lead}h antes"
    await update.effective_message.reply_text(
        f"✅ Tarea #{task_id} *{data['title']}* creada ({rem_note}).",
        parse_mode=ParseMode.MARKDOWN,
    )
    from .group import refresh_pinned_message
    await refresh_pinned_message(context, group_id)
    context.user_data.pop("newtask", None)
    return ConversationHandler.END


async def newtask_reminder(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    parts = query.data.split(":")
    if parts[1] == "custom":
        await query.edit_message_text(
            "Escribe `<lead> <cantidad>` (p.ej. `2d 3` = 3 avisos desde 48h antes):",
            parse_mode=ParseMode.MARKDOWN,
        )
        return NT_REMINDER
    lead, count = int(parts[1]), int(parts[2])
    await query.edit_message_reply_markup(reply_markup=None)
    return await _finalize_newtask(update, context, lead, count)


async def newtask_reminder_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Custom reminder typed as '<lead> <count>' (e.g. '2d 3')."""
    parts = update.message.text.strip().split()
    if len(parts) != 2:
        await update.message.reply_text("Formato: `<lead> <cantidad>`, p.ej. `2d 3`.", parse_mode=ParseMode.MARKDOWN)
        return NT_REMINDER
    lead_str, count_str = parts
    try:
        if lead_str.lower().endswith("d"):
            lead = int(lead_str[:-1]) * 24
        elif lead_str.lower().endswith("h"):
            lead = int(lead_str[:-1])
        else:
            lead = int(lead_str)
        count = int(count_str)
        if lead < 1 or count < 1:
            raise ValueError
    except ValueError:
        await update.message.reply_text("Valores inválidos. Ej.: `2d 3` o `12h 1`.", parse_mode=ParseMode.MARKDOWN)
        return NT_REMINDER
    return await _finalize_newtask(update, context, lead, count)


async def newtask_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data.pop("newtask", None)
    await update.message.reply_text("Cancelado.")
    return ConversationHandler.END


# ── /alltasks ─────────────────────────────────────────────────────────────────

@private_only
@require_superadmin
async def cmd_alltasks(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    args = context.args
    with get_session() as s:
        if args:
            name_filter = " ".join(args).lower()
            groups = [g for g in list_groups(s) if name_filter in g.name.lower()]
        else:
            groups = list_groups(s)

        lines = []
        for group in groups:
            from ..services import list_group_tasks
            tasks = list_group_tasks(s, group.id, include_closed=True)
            lines.append(render_task_list_private(tasks, title=f"Grupo: {group.name}"))

    text = "\n\n".join(lines) if lines else "_Sin tareas._"
    await update.message.reply_text(text, parse_mode=ParseMode.MARKDOWN)


# ── /users ────────────────────────────────────────────────────────────────────

@private_only
@require_superadmin
async def cmd_users(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    with get_session() as s:
        users = list_users(s)
    await update.message.reply_text(
        "*Usuarios*\n\n" + render_user_list(users), parse_mode=ParseMode.MARKDOWN
    )


@private_only
@require_superadmin
async def cmd_approve(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not context.args:
        await update.message.reply_text("Uso: `/approve <telegram_id>`", parse_mode=ParseMode.MARKDOWN)
        return
    try:
        tid = int(context.args[0])
    except ValueError:
        await update.message.reply_text("ID inválido.")
        return
    with get_session() as s:
        target = get_user_by_telegram_id(s, tid)
        if not target:
            await update.message.reply_text("Usuario no encontrado.")
            return
        approve_user(s, target.id)
    await update.message.reply_text(f"Usuario `{tid}` aprobado.", parse_mode=ParseMode.MARKDOWN)
    try:
        await context.bot.send_message(
            chat_id=tid,
            text="Tu cuenta ha sido aprobada. Ya puedes usar el bot.",
        )
    except Exception:
        pass


@private_only
@require_superadmin
async def cmd_suspend(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not context.args:
        await update.message.reply_text("Uso: `/suspend <telegram_id>`", parse_mode=ParseMode.MARKDOWN)
        return
    try:
        tid = int(context.args[0])
    except ValueError:
        await update.message.reply_text("ID inválido.")
        return
    with get_session() as s:
        target = get_user_by_telegram_id(s, tid)
        if not target:
            await update.message.reply_text("Usuario no encontrado.")
            return
        suspend_user(s, target.id)
    await update.message.reply_text(f"Usuario `{tid}` suspendido.", parse_mode=ParseMode.MARKDOWN)


# ── /groupadmin ───────────────────────────────────────────────────────────────

@private_only
@require_superadmin
async def cmd_groupadmin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Usage: /groupadmin <nombre grupo> <telegram_id> <add|remove>
    Last two args are always numeric telegram_id and action keyword.
    Everything before them is the group name.
    """
    args = context.args
    if len(args) < 3:
        await update.message.reply_text(
            "Uso: `/groupadmin <nombre grupo> <telegram_id> <add|remove>`",
            parse_mode=ParseMode.MARKDOWN,
        )
        return
    action = args[-1].lower()
    if action not in ("add", "remove"):
        await update.message.reply_text("El último argumento debe ser `add` o `remove`.", parse_mode=ParseMode.MARKDOWN)
        return
    try:
        tid = int(args[-2])
    except ValueError:
        await update.message.reply_text("El penúltimo argumento debe ser el telegram_id numérico.")
        return
    group_name = " ".join(args[:-2])

    with get_session() as s:
        group = find_group_by_name(s, group_name)
        if not group:
            await update.message.reply_text(
                f"Grupo *{group_name}* no encontrado.", parse_mode=ParseMode.MARKDOWN
            )
            return
        target = get_user_by_telegram_id(s, tid)
        if not target:
            await update.message.reply_text("Usuario no encontrado.")
            return
        is_admin = action == "add"
        add_member(s, group.id, target.id, is_group_admin=is_admin)
        if action == "remove":
            set_group_admin(s, group.id, target.id, False)
        gname = group.name

    verb = "nombrado admin" if is_admin else "quitado como admin"
    await update.message.reply_text(
        f"Usuario `{tid}` {verb} en el grupo *{gname}*.", parse_mode=ParseMode.MARKDOWN
    )


# ── /setremindermode ──────────────────────────────────────────────────────────

@private_only
@require_superadmin
async def cmd_setremindermode(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    with get_session() as s:
        groups = list_groups(s)
    if not groups:
        await update.message.reply_text("No hay grupos.")
        return
    context.user_data["rmode_groups"] = {g.id: g for g in groups}
    await update.message.reply_text(
        "Selecciona el grupo:", reply_markup=build_group_select_keyboard(groups)
    )


async def handle_rmode_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    _, group_id_str, mode_str = query.data.split(":")
    group_id = int(group_id_str)
    mode = ReminderMode.GROUP if mode_str == "group" else ReminderMode.PRIVATE
    with get_session() as s:
        group = set_reminder_mode(s, group_id, mode)
        name = group.name if group else "?"
    label = "al grupo" if mode == ReminderMode.GROUP else "por privado"
    await query.edit_message_text(f"Recordatorios del grupo *{name}* configurados: {label}.", parse_mode=ParseMode.MARKDOWN)


# ── Super-admin button panel ──────────────────────────────────────────────────

async def handle_sa_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Super-admin panel sections: sa:pending | sa:groups | sa:reg | sareg:<gid>."""
    query = update.callback_query
    await query.answer()
    tg = update.effective_user
    with get_session() as s:
        user = get_user_by_telegram_id(s, tg.id)
        if not user or user.role != UserRole.SUPER_ADMIN:
            await query.answer("Acceso denegado.", show_alert=True)
            return

        action = query.data.split(":", 1)[1]

        if action == "pending":
            pending = list_pending_users(s)
            if not pending:
                await query.edit_message_text(
                    "No hay usuarios pendientes.", reply_markup=build_superadmin_panel()
                )
                return
            await query.edit_message_text(
                "*Usuarios pendientes* (✅ aprobar / 🚫 suspender):",
                reply_markup=build_pending_users_keyboard(pending),
                parse_mode=ParseMode.MARKDOWN,
            )
            return

        if action == "groups":
            text = "*Grupos registrados*\n\n" + render_group_list(list_groups(s))
            await query.edit_message_text(
                text, reply_markup=build_superadmin_panel(), parse_mode=ParseMode.MARKDOWN
            )
            return

        if action == "reg":
            groups = [g for g in list_groups(s) if g.telegram_chat_id]
            if not groups:
                await query.edit_message_text(
                    "No hay grupos vinculados a un chat.", reply_markup=build_superadmin_panel()
                )
                return
            await query.edit_message_text(
                "¿En qué grupo reenvío el botón de registro?",
                reply_markup=build_group_pick_keyboard(groups, "sareg"),
            )
            return


async def handle_sareg_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Re-post the register button to a chosen group (sareg:<group_id>)."""
    query = update.callback_query
    await query.answer()
    group_id = int(query.data.split(":")[1])
    with get_session() as s:
        group = get_group_by_id(s, group_id)
        if not group or not group.telegram_chat_id:
            await query.edit_message_text("Grupo no válido.")
            return
        chat_id, name = group.telegram_chat_id, group.name
    from .group import post_register_message
    try:
        await post_register_message(context, chat_id, group_id, name)
        await query.edit_message_text(
            f"📌 Botón de registro reenviado a *{name}*.",
            reply_markup=build_superadmin_panel(),
            parse_mode=ParseMode.MARKDOWN,
        )
    except Exception as e:
        logger.warning("Could not re-post register message: %s", e)
        await query.edit_message_text(
            f"⚠️ No pude publicar en *{name}*. ¿El bot sigue en el grupo?",
            reply_markup=build_superadmin_panel(),
            parse_mode=ParseMode.MARKDOWN,
        )


async def handle_approve_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """sapp:<telegram_id> approve | sasp:<telegram_id> suspend."""
    query = update.callback_query
    prefix, tid_str = query.data.split(":")
    tid = int(tid_str)
    with get_session() as s:
        user = get_user_by_telegram_id(s, update.effective_user.id)
        if not user or user.role != UserRole.SUPER_ADMIN:
            await query.answer("Acceso denegado.", show_alert=True)
            return
        target = get_user_by_telegram_id(s, tid)
        if not target:
            await query.answer("Usuario no encontrado.", show_alert=True)
            return
        if prefix == "sapp":
            approve_user(s, target.id)
            note = "✅ aprobado"
        else:
            suspend_user(s, target.id)
            note = "🚫 suspendido"
        pending = list_pending_users(s)

    await query.answer(f"Usuario {note}.")
    if prefix == "sapp":
        try:
            await context.bot.send_message(
                chat_id=tid, text="Tu cuenta ha sido aprobada. Ya puedes usar el bot. Pulsa /menu."
            )
        except Exception:
            pass
    if not pending:
        await query.edit_message_text(
            "No quedan usuarios pendientes.", reply_markup=build_superadmin_panel()
        )
    else:
        await query.edit_message_text(
            "*Usuarios pendientes* (✅ aprobar / 🚫 suspender):",
            reply_markup=build_pending_users_keyboard(pending),
            parse_mode=ParseMode.MARKDOWN,
        )
