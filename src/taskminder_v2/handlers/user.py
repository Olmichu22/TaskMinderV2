from __future__ import annotations

from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from ..config import settings
from ..db import get_session
from ..keyboards import build_main_menu
from ..models import UserRole
from ..renderers import render_task_list_private
from ..services import get_or_create_user, get_user_groups, list_user_tasks
from ._common import private_only, require_approved


@private_only
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    tg = update.effective_user
    with get_session() as s:
        user = get_or_create_user(
            s,
            telegram_id=tg.id,
            name=tg.full_name,
            username=tg.username,
            bootstrap_admin_id=settings.admin_telegram_id,
        )
        is_superadmin = user.role == UserRole.SUPER_ADMIN
        is_approved = user.is_approved
        memberships = get_user_groups(s, user.id)
        group_names = [m.group.name for m in memberships]
        is_group_admin = is_superadmin or any(m.is_group_admin for m in memberships)

    if is_superadmin:
        role_str = "super-admin"
    elif is_approved:
        role_str = "usuario aprobado"
    else:
        role_str = "pendiente de aprobación"

    groups_str = ", ".join(group_names) if group_names else "_ninguno_"

    markup = build_main_menu(is_approved, is_group_admin, is_superadmin) if is_approved else None
    await update.message.reply_text(
        f"Hola, *{tg.full_name}*.\n\n"
        f"Rol: {role_str}\n"
        f"Grupos: {groups_str}\n\n"
        f"Elige una opción o usa /help para ver los comandos.",
        reply_markup=markup,
        parse_mode=ParseMode.MARKDOWN,
    )


@private_only
async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    tg = update.effective_user
    with get_session() as s:
        from ..services import get_user_by_telegram_id
        user = get_user_by_telegram_id(s, tg.id)

    is_superadmin = user and user.role == UserRole.SUPER_ADMIN

    base_cmds = (
        "/start — Ver tu perfil y grupos\n"
        "/menu — Menú de botones\n"
        "/mytasks — Mis tareas pendientes\n"
        "/help — Esta ayuda"
    )
    admin_cmds = (
        "\n\n*Comandos de admin de grupo:*\n"
        "/newtask — Crear tarea\n"
        "/closetask <id> — Cerrar tarea\n"
        "/tasks — Ver tareas de tus grupos\n"
        "/members — Gestionar miembros\n"
        "/settaskreminder — Configurar recordatorios de una tarea"
    )
    superadmin_cmds = (
        "\n\n*Comandos de super-admin:*\n"
        "/groups — Ver todos los grupos\n"
        "/registergroup — Registrar un grupo de Telegram\n"
        "/linkgroup — Vincular grupo a chat\n"
        "/alltasks — Ver todas las tareas\n"
        "/users — Gestionar usuarios\n"
        "/approve — Aprobar usuario\n"
        "/suspend — Suspender usuario\n"
        "/groupadmin — Asignar/quitar admin de grupo\n"
        "/setremindermode — Configurar recordatorios"
    )

    text = f"*Comandos disponibles:*\n\n{base_cmds}"
    if is_superadmin:
        text += admin_cmds + superadmin_cmds
    elif user:
        with get_session() as s:
            from ..services import get_admin_groups
            admin_groups = get_admin_groups(s, user.id) if user else []
        if admin_groups:
            text += admin_cmds

    await update.message.reply_text(text, parse_mode=ParseMode.MARKDOWN)


@private_only
@require_approved
async def cmd_mytasks(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    tg = update.effective_user
    with get_session() as s:
        from ..services import get_user_by_telegram_id
        user = get_user_by_telegram_id(s, tg.id)
        tasks = list_user_tasks(s, user.id)

    text = render_task_list_private(tasks, title="Mis tareas")
    await update.message.reply_text(text, parse_mode=ParseMode.MARKDOWN)
