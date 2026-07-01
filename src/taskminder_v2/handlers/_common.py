from __future__ import annotations

import functools
import logging
from typing import Callable

from telegram import Update
from telegram.ext import ContextTypes

from ..config import settings
from ..db import get_session
from ..models import UserRole
from ..services import get_admin_groups, get_or_create_user, get_user_by_telegram_id

logger = logging.getLogger(__name__)


def _get_tg_user(update: Update):
    return update.effective_user


async def _load_user(update: Update):
    tg = _get_tg_user(update)
    with get_session() as s:
        return get_or_create_user(
            s,
            telegram_id=tg.id,
            name=tg.full_name,
            username=tg.username,
            bootstrap_admin_id=settings.admin_telegram_id,
        )


def private_only(func: Callable) -> Callable:
    @functools.wraps(func)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type != "private":
            await update.message.reply_text("Este comando solo está disponible en chat privado.")
            return
        return await func(update, context)
    return wrapper


def require_approved(func: Callable) -> Callable:
    @functools.wraps(func)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        tg = _get_tg_user(update)
        with get_session() as s:
            user = get_or_create_user(
                s,
                telegram_id=tg.id,
                name=tg.full_name,
                username=tg.username,
                bootstrap_admin_id=settings.admin_telegram_id,
            )
            if user.is_suspended:
                await update.effective_message.reply_text("Tu cuenta está suspendida.")
                return
            if not user.is_approved:
                await update.effective_message.reply_text(
                    "Tu cuenta aún no está aprobada. Contacta con el administrador."
                )
                return
        return await func(update, context)
    return wrapper


def require_superadmin(func: Callable) -> Callable:
    @functools.wraps(func)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        tg = _get_tg_user(update)
        with get_session() as s:
            user = get_user_by_telegram_id(s, tg.id)
        if not user or user.role != UserRole.SUPER_ADMIN:
            await update.effective_message.reply_text("Acceso denegado.")
            return
        return await func(update, context)
    return wrapper


def require_group_admin(func: Callable) -> Callable:
    """Requires group-admin in at least one group, or super-admin."""
    @functools.wraps(func)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        tg = _get_tg_user(update)
        with get_session() as s:
            user = get_user_by_telegram_id(s, tg.id)
            if not user:
                await update.effective_message.reply_text("Acceso denegado.")
                return
            if user.role == UserRole.SUPER_ADMIN:
                return await func(update, context)
            admin_groups = get_admin_groups(s, user.id)
        if not admin_groups:
            await update.effective_message.reply_text("Acceso denegado.")
            return
        return await func(update, context)
    return wrapper
