from __future__ import annotations

from telegram.ext import (
    Application,
    CallbackQueryHandler,
    ChatMemberHandler,
    CommandHandler,
    ConversationHandler,
    MessageHandler,
    filters,
)

from .handlers import group as grp_handlers
from .handlers import groupadmin, menu, superadmin, user
from .handlers.superadmin import NT_ASSIGNEES, NT_DATE, NT_DESC, NT_GROUP, NT_REMINDER, NT_TITLE


def build_application(token: str) -> Application:
    app = Application.builder().token(token).build()

    # ── User commands ──────────────────────────────────────────────────────────
    app.add_handler(CommandHandler("start", user.cmd_start))
    app.add_handler(CommandHandler("help", user.cmd_help))
    app.add_handler(CommandHandler("mytasks", user.cmd_mytasks))
    app.add_handler(CommandHandler("menu", menu.cmd_menu))

    # ── Group-admin commands ───────────────────────────────────────────────────
    app.add_handler(CommandHandler("tasks", groupadmin.cmd_tasks))
    app.add_handler(CommandHandler("closetask", groupadmin.cmd_closetask))
    app.add_handler(CommandHandler("members", groupadmin.cmd_members))
    app.add_handler(CommandHandler("settaskreminder", groupadmin.cmd_settaskreminder))

    # ── Super-admin commands ───────────────────────────────────────────────────
    app.add_handler(CommandHandler("groups", superadmin.cmd_groups))
    app.add_handler(CommandHandler("registergroup", superadmin.cmd_registergroup))
    app.add_handler(CommandHandler("linkgroup", superadmin.cmd_linkgroup))
    app.add_handler(CommandHandler("alltasks", superadmin.cmd_alltasks))
    app.add_handler(CommandHandler("users", superadmin.cmd_users))
    app.add_handler(CommandHandler("approve", superadmin.cmd_approve))
    app.add_handler(CommandHandler("suspend", superadmin.cmd_suspend))
    app.add_handler(CommandHandler("groupadmin", superadmin.cmd_groupadmin))
    app.add_handler(CommandHandler("setremindermode", superadmin.cmd_setremindermode))

    # ── /newtask conversation (command or 'Nueva tarea' button) ────────────────
    # Registered BEFORE the generic menu handler so 'menu:newtask' starts the conversation.
    newtask_conv = ConversationHandler(
        entry_points=[
            CommandHandler("newtask", superadmin.newtask_start),
            CallbackQueryHandler(superadmin.newtask_start, pattern=r"^menu:newtask$"),
        ],
        states={
            NT_GROUP: [CallbackQueryHandler(superadmin.newtask_group, pattern=r"^grpsel:")],
            NT_TITLE: [MessageHandler(filters.TEXT & ~filters.COMMAND, superadmin.newtask_title)],
            NT_DESC: [MessageHandler(filters.TEXT & ~filters.COMMAND, superadmin.newtask_desc)],
            NT_DATE: [
                CallbackQueryHandler(superadmin.newtask_date_preset, pattern=r"^dpre:"),
                MessageHandler(filters.TEXT & ~filters.COMMAND, superadmin.newtask_date_text),
            ],
            NT_ASSIGNEES: [CallbackQueryHandler(superadmin.newtask_assignees, pattern=r"^(asgn:|cancel$)")],
            NT_REMINDER: [
                CallbackQueryHandler(superadmin.newtask_reminder, pattern=r"^nrem:"),
                MessageHandler(filters.TEXT & ~filters.COMMAND, superadmin.newtask_reminder_text),
            ],
        },
        fallbacks=[CommandHandler("cancel", superadmin.newtask_cancel)],
        per_chat=True,
    )
    app.add_handler(newtask_conv)

    # ── Menu / button navigation ───────────────────────────────────────────────
    app.add_handler(CallbackQueryHandler(menu.handle_menu_callback, pattern=r"^menu:"))
    app.add_handler(CallbackQueryHandler(menu.handle_group_pick, pattern=r"^(tmgr|mempick|rmodepick):"))
    app.add_handler(CallbackQueryHandler(menu.handle_utask_callback, pattern=r"^utask:"))

    # ── Task / member management callbacks ─────────────────────────────────────
    app.add_handler(CallbackQueryHandler(grp_handlers.handle_mark_callback, pattern=r"^mark:"))
    app.add_handler(CallbackQueryHandler(groupadmin.handle_tsel_callback, pattern=r"^tsel:"))
    app.add_handler(CallbackQueryHandler(groupadmin.handle_close_callback, pattern=r"^close:"))
    app.add_handler(CallbackQueryHandler(groupadmin.handle_trem_callback, pattern=r"^trem:"))
    app.add_handler(CallbackQueryHandler(groupadmin.handle_tremset_callback, pattern=r"^tremset:"))
    app.add_handler(CallbackQueryHandler(groupadmin.handle_memrm_callback, pattern=r"^memrm:"))
    app.add_handler(CallbackQueryHandler(groupadmin.handle_forceclose_callback, pattern=r"^forceclose:"))
    app.add_handler(CallbackQueryHandler(groupadmin.handle_deltask_callback, pattern=r"^deltask:"))

    # ── Super-admin panel callbacks ────────────────────────────────────────────
    app.add_handler(CallbackQueryHandler(superadmin.handle_sa_callback, pattern=r"^sa:"))
    app.add_handler(CallbackQueryHandler(superadmin.handle_sareg_callback, pattern=r"^sareg:"))
    app.add_handler(CallbackQueryHandler(superadmin.handle_approve_callback, pattern=r"^(sapp|sasp):"))
    app.add_handler(CallbackQueryHandler(superadmin.handle_rmode_callback, pattern=r"^rmode:"))

    # ── Group registration button ──────────────────────────────────────────────
    app.add_handler(CallbackQueryHandler(grp_handlers.handle_register_callback, pattern=r"^reg:"))
    app.add_handler(CallbackQueryHandler(_noop_cancel, pattern=r"^cancel$"))

    # ── Group membership events ────────────────────────────────────────────────
    app.add_handler(
        ChatMemberHandler(grp_handlers.on_bot_added_to_group, ChatMemberHandler.MY_CHAT_MEMBER)
    )

    # ── Reminder job ──────────────────────────────────────────────────────────
    job_queue = app.job_queue
    job_queue.run_repeating(grp_handlers.check_reminders, interval=3600, first=60)

    return app


async def _noop_cancel(update, context):
    await update.callback_query.answer()
    await update.callback_query.edit_message_reply_markup(reply_markup=None)
