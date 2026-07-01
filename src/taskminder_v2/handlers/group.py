from __future__ import annotations

import logging
from datetime import datetime, timedelta

from telegram import Update
from telegram.constants import ParseMode
from telegram.error import BadRequest
from telegram.ext import ContextTypes

from ..config import settings
from ..db import get_session
from ..keyboards import build_register_keyboard, build_task_mark_keyboard
from ..models import ReminderMode
from ..renderers import render_pinned_message
from ..services import (
    add_member,
    get_group_by_chat_id,
    get_or_create_user,
    get_pending_reminder_tasks,
    get_user_by_telegram_id,
    list_group_tasks,
    record_reminder_sent,
    set_pinned_message,
    toggle_assignment_completion,
)

logger = logging.getLogger(__name__)


async def refresh_pinned_message(context: ContextTypes.DEFAULT_TYPE, group_id: int) -> None:
    """Rebuild and edit the pinned message for a group. Posts a new one if none exists."""
    with get_session() as s:
        from ..services import get_group_by_id
        group = get_group_by_id(s, group_id)
        if not group or not group.telegram_chat_id:
            return
        tasks = list_group_tasks(s, group_id)
        text = render_pinned_message(group, tasks)
        keyboard = build_task_mark_keyboard(tasks)
        chat_id = group.telegram_chat_id
        pinned_id = group.pinned_message_id

    if pinned_id:
        try:
            await context.bot.edit_message_text(
                chat_id=chat_id,
                message_id=pinned_id,
                text=text,
                reply_markup=keyboard,
                parse_mode=ParseMode.MARKDOWN,
            )
            return
        except BadRequest:
            pass  # message deleted or too old — post a new one

    msg = await context.bot.send_message(
        chat_id=chat_id,
        text=text,
        reply_markup=keyboard,
        parse_mode=ParseMode.MARKDOWN,
    )
    try:
        await context.bot.pin_chat_message(chat_id=chat_id, message_id=msg.message_id)
    except BadRequest:
        pass
    with get_session() as s:
        set_pinned_message(s, group_id, msg.message_id)


async def on_bot_added_to_group(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Notify super-admin when bot is added to a new group."""
    new_status = update.my_chat_member.new_chat_member.status
    # Only notify on join, not on leave/kick
    if new_status not in ("member", "administrator"):
        return
    chat = update.effective_chat
    await context.bot.send_message(
        chat_id=settings.admin_telegram_id,
        text=(
            f"El bot fue añadido al grupo *{chat.title}*\n"
            f"Chat ID: `{chat.id}`\n\n"
            f"Usa `/registergroup {chat.id} <nombre>` para registrarlo."
        ),
        parse_mode=ParseMode.MARKDOWN,
    )


async def post_register_message(
    context: ContextTypes.DEFAULT_TYPE, chat_id: int, group_id: int, group_name: str
) -> None:
    """Publish a message with a self-registration button in the group chat."""
    await context.bot.send_message(
        chat_id=chat_id,
        text=(
            f"👋 *{group_name}* está activo en TaskMinder.\n\n"
            "Pulsa el botón para registrarte y poder recibir tareas."
        ),
        reply_markup=build_register_keyboard(group_id),
        parse_mode=ParseMode.MARKDOWN,
    )


async def handle_register_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Self-registration via the group 'Registrarme' button (reg:<group_id>)."""
    query = update.callback_query
    group_id = int(query.data.split(":")[1])
    tg_user = update.effective_user

    with get_session() as s:
        from ..services import get_group_by_id
        group = get_group_by_id(s, group_id)
        if not group:
            await query.answer("Este grupo ya no está registrado.", show_alert=True)
            return
        user = get_or_create_user(
            s,
            telegram_id=tg_user.id,
            name=tg_user.full_name,
            username=tg_user.username,
            bootstrap_admin_id=settings.admin_telegram_id,
        )
        if not user.is_suspended:
            user.is_approved = True
        add_member(s, group.id, user.id)

    await query.answer("✅ Te has registrado correctamente.", show_alert=True)


async def handle_mark_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle mark:{task_id} callbacks from group pinned message buttons."""
    query = update.callback_query
    await query.answer()

    task_id = int(query.data.split(":")[1])
    tg_user = update.effective_user

    with get_session() as s:
        user = get_user_by_telegram_id(s, tg_user.id)
        if not user:
            await query.answer("No estás registrado en el sistema.", show_alert=True)
            return

        assignment = toggle_assignment_completion(s, task_id, user.id)
        if not assignment:
            await query.answer("No tienes esta tarea asignada.", show_alert=True)
            return

        done = assignment.completed_at is not None
        group = get_group_by_chat_id(s, update.effective_chat.id)
        group_id = group.id if group else None

    if done:
        await query.answer("✅ Tarea marcada como completada.")
    else:
        await query.answer("↩️ Tarea desmarcada.")

    if group_id:
        await refresh_pinned_message(context, group_id)


async def check_reminders(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Periodic job: send scheduled reminders for tasks."""
    now = datetime.utcnow()
    with get_session() as s:
        tasks = get_pending_reminder_tasks(s)

    for task in tasks:
        due = task.due_date.replace(tzinfo=None)
        lead = task.reminder_lead_hours or settings.default_reminder_hours
        total = task.reminder_total
        sent = task.reminders_sent

        # Reminder i fires at: due - lead_hours + i * (lead_hours / total)
        interval_hours = lead / total
        next_at = due - timedelta(hours=lead) + timedelta(hours=sent * interval_hours)
        if now < next_at:
            continue

        pending = [a for a in task.assignments if not a.completed_at]
        group = task.group

        if pending and group:
            overdue = due < now
            prefix = "⚠️ VENCIDA" if overdue else "⏰ Recordatorio"
            due_str = due.strftime("%d/%m")
            num_tag = f" ({sent + 1}/{total})" if total > 1 else ""
            msg = f"{prefix}{num_tag}: *{task.title}* (📅 {due_str})"

            if group.reminder_mode == ReminderMode.GROUP and group.telegram_chat_id:
                mentions = " ".join(
                    f"@{a.user.username}" if a.user.username else a.user.name
                    for a in pending
                )
                try:
                    await context.bot.send_message(
                        chat_id=group.telegram_chat_id,
                        text=f"{msg}\n{mentions}",
                        parse_mode=ParseMode.MARKDOWN,
                    )
                except Exception as e:
                    logger.warning("Could not send group reminder for task %d: %s", task.id, e)
            else:
                for assignment in pending:
                    try:
                        await context.bot.send_message(
                            chat_id=assignment.user.telegram_id,
                            text=msg,
                            parse_mode=ParseMode.MARKDOWN,
                        )
                    except Exception as e:
                        logger.warning(
                            "Could not send private reminder to user %d: %s",
                            assignment.user.telegram_id,
                            e,
                        )

        with get_session() as s:
            record_reminder_sent(s, task.id)
