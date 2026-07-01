from __future__ import annotations

import logging

from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from ..config import settings
from ..db import get_session
from ..keyboards import (
    build_group_pick_keyboard,
    build_main_menu,
    build_member_manage_keyboard,
    build_reminder_mode_keyboard,
    build_superadmin_panel,
    build_task_manage_list,
    build_user_tasks_keyboard,
)
from ..models import UserRole
from ..renderers import render_group_list, render_task_list_private
from ..services import (
    get_admin_groups,
    get_group_by_id,
    get_or_create_user,
    get_user_by_telegram_id,
    get_user_groups,
    list_group_tasks,
    list_groups,
    list_members,
    list_user_tasks,
    toggle_assignment_completion,
)

logger = logging.getLogger(__name__)


# ── Helpers ─────────────────────────────────────────────────────────────────────

def _admin_groups(session, user):
    """Groups the user can administer: all groups for super-admin, else their admin groups."""
    if user.role == UserRole.SUPER_ADMIN:
        return list_groups(session)
    return get_admin_groups(session, user.id)


def _home_markup(session, user):
    is_superadmin = user.role == UserRole.SUPER_ADMIN
    is_group_admin = is_superadmin or bool(get_admin_groups(session, user.id))
    return build_main_menu(user.is_approved, is_group_admin, is_superadmin)


# ── /menu and main menu ─────────────────────────────────────────────────────────

async def cmd_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_chat.type != "private":
        return
    tg = update.effective_user
    with get_session() as s:
        user = get_or_create_user(
            s,
            telegram_id=tg.id,
            name=tg.full_name,
            username=tg.username,
            bootstrap_admin_id=settings.admin_telegram_id,
        )
        if not user.is_approved:
            await update.message.reply_text(
                "Tu cuenta aún no está aprobada. Pulsa *Registrarme* en tu grupo o "
                "espera a que el administrador te apruebe.",
                parse_mode=ParseMode.MARKDOWN,
            )
            return
        markup = _home_markup(s, user)
    await update.message.reply_text("¿Qué quieres hacer?", reply_markup=markup)


async def handle_menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    section = query.data.split(":", 1)[1]
    tg = update.effective_user

    with get_session() as s:
        user = get_user_by_telegram_id(s, tg.id)
        if not user or not user.is_approved:
            await query.edit_message_text("Tu cuenta no está aprobada.")
            return

        if section == "home":
            await query.edit_message_text(
                "¿Qué quieres hacer?", reply_markup=_home_markup(s, user)
            )
            return

        if section == "mytasks":
            tasks = list_user_tasks(s, user.id)
            text = render_task_list_private(tasks, title="Mis tareas")
            await query.edit_message_text(
                text, reply_markup=build_user_tasks_keyboard(tasks), parse_mode=ParseMode.MARKDOWN
            )
            return

        if section == "mygroups":
            memberships = get_user_groups(s, user.id)
            names = "\n".join(f"• {m.group.name}" for m in memberships) or "_Ninguno._"
            await query.edit_message_text(
                f"*Tus grupos:*\n{names}",
                reply_markup=_home_markup(s, user),
                parse_mode=ParseMode.MARKDOWN,
            )
            return

        if section in ("tasksmgr", "members", "rmode"):
            groups = _admin_groups(s, user)
            if not groups:
                await query.edit_message_text("No administras ningún grupo.")
                return
            if len(groups) == 1:
                await _show_group_action(query, s, section, groups[0])
                return
            prefix = {"tasksmgr": "tmgr", "members": "mempick", "rmode": "rmodepick"}[section]
            await query.edit_message_text(
                "Elige un grupo:", reply_markup=build_group_pick_keyboard(groups, prefix)
            )
            return

        if section == "admin":
            if user.role != UserRole.SUPER_ADMIN:
                await query.answer("Acceso denegado.", show_alert=True)
                return
            await query.edit_message_text(
                "*Panel de super-admin*", reply_markup=build_superadmin_panel(),
                parse_mode=ParseMode.MARKDOWN,
            )
            return


async def handle_utask_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Toggle completion of the user's own task from the 'Mis tareas' view."""
    query = update.callback_query
    task_id = int(query.data.split(":")[1])
    tg = update.effective_user

    affected_group_id = None
    with get_session() as s:
        user = get_user_by_telegram_id(s, tg.id)
        if not user:
            await query.answer("No estás registrado.", show_alert=True)
            return
        assignment = toggle_assignment_completion(s, task_id, user.id)
        if not assignment:
            await query.answer("No tienes esta tarea asignada.", show_alert=True)
            return
        done = assignment.completed_at is not None
        affected_group_id = assignment.task.group_id
        # Re-render the list
        tasks = list_user_tasks(s, user.id)
        text = render_task_list_private(tasks, title="Mis tareas")
        markup = build_user_tasks_keyboard(tasks)

    await query.answer("✅ Completada." if done else "↩️ Desmarcada.")
    await query.edit_message_text(text, reply_markup=markup, parse_mode=ParseMode.MARKDOWN)

    if affected_group_id:
        from .group import refresh_pinned_message
        await refresh_pinned_message(context, affected_group_id)


async def _show_group_action(query, session, section: str, group) -> None:
    """Render the action screen for a single chosen group."""
    if section == "tasksmgr":
        tasks = list_group_tasks(session, group.id)
        text = render_task_list_private(tasks, title=f"Tareas — {group.name}")
        if not tasks:
            await query.edit_message_text(text, parse_mode=ParseMode.MARKDOWN)
            return
        await query.edit_message_text(
            text, reply_markup=build_task_manage_list(tasks), parse_mode=ParseMode.MARKDOWN
        )
    elif section == "members":
        members = list_members(session, group.id)
        if not members:
            await query.edit_message_text(f"El grupo *{group.name}* no tiene miembros.", parse_mode=ParseMode.MARKDOWN)
            return
        await query.edit_message_text(
            f"*Miembros de {group.name}* — pulsa para quitar:",
            reply_markup=build_member_manage_keyboard(members, group.id),
            parse_mode=ParseMode.MARKDOWN,
        )
    elif section == "rmode":
        label = "al grupo" if group.reminder_mode.value == "group" else "por privado"
        await query.edit_message_text(
            f"Recordatorios de *{group.name}*: actualmente *{label}*.\nElige destino:",
            reply_markup=build_reminder_mode_keyboard(group.id),
            parse_mode=ParseMode.MARKDOWN,
        )


# ── Group-pick follow-ups (tmgr / mempick / rmodepick) ───────────────────────────

async def handle_group_pick(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    prefix, gid_str = query.data.split(":")
    group_id = int(gid_str)
    section = {"tmgr": "tasksmgr", "mempick": "members", "rmodepick": "rmode"}[prefix]
    with get_session() as s:
        group = get_group_by_id(s, group_id)
        if not group:
            await query.edit_message_text("Grupo no encontrado.")
            return
        await _show_group_action(query, s, section, group)
