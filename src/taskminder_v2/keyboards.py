from __future__ import annotations

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from .models import Task, TaskAssignment


def build_task_mark_keyboard(tasks: list[Task]) -> InlineKeyboardMarkup:
    """One button per open task for the pinned group message."""
    buttons = []
    row: list[InlineKeyboardButton] = []
    for i, task in enumerate(tasks):
        all_done = task.assignments and all(a.completed_at for a in task.assignments)
        label = f"{'✅' if all_done else '⬜'} {task.id}. {task.title[:20]}"
        row.append(InlineKeyboardButton(label, callback_data=f"mark:{task.id}"))
        if len(row) == 2:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)
    return InlineKeyboardMarkup(buttons)


def build_group_select_keyboard(groups: list) -> InlineKeyboardMarkup:
    buttons = [
        [InlineKeyboardButton(g.name, callback_data=f"grpsel:{g.id}")]
        for g in groups
    ]
    buttons.append([InlineKeyboardButton("❌ Cancelar", callback_data="cancel")])
    return InlineKeyboardMarkup(buttons)


def build_assignee_keyboard(members: list, selected: set[int]) -> InlineKeyboardMarkup:
    buttons = []
    for m in members:
        uid = m.user_id
        handle = f"@{m.user.username}" if m.user.username else m.user.name
        tick = "✅ " if uid in selected else ""
        buttons.append(
            [InlineKeyboardButton(f"{tick}{handle}", callback_data=f"asgn:{uid}")]
        )
    buttons.append([InlineKeyboardButton("✔️ Confirmar", callback_data="asgn:confirm")])
    buttons.append([InlineKeyboardButton("❌ Cancelar", callback_data="cancel")])
    return InlineKeyboardMarkup(buttons)


def build_reminder_mode_keyboard(group_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("💬 Al grupo", callback_data=f"rmode:{group_id}:group"),
                InlineKeyboardButton("🔒 Por privado", callback_data=f"rmode:{group_id}:private"),
            ]
        ]
    )


def build_confirm_keyboard(yes_data: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("✅ Sí", callback_data=yes_data),
                InlineKeyboardButton("❌ No", callback_data="cancel"),
            ]
        ]
    )


# ── Menu / button-driven UI ────────────────────────────────────────────────────

_BACK_HOME = InlineKeyboardButton("⬅️ Menú", callback_data="menu:home")


def build_main_menu(
    is_approved: bool, is_group_admin: bool, is_superadmin: bool
) -> InlineKeyboardMarkup:
    """Role-aware root menu shown on /start and /menu."""
    rows: list[list[InlineKeyboardButton]] = []
    if is_approved:
        rows.append(
            [
                InlineKeyboardButton("📋 Mis tareas", callback_data="menu:mytasks"),
                InlineKeyboardButton("👥 Mis grupos", callback_data="menu:mygroups"),
            ]
        )
    if is_group_admin or is_superadmin:
        rows.append(
            [
                InlineKeyboardButton("➕ Nueva tarea", callback_data="menu:newtask"),
                InlineKeyboardButton("⚙️ Gestionar tareas", callback_data="menu:tasksmgr"),
            ]
        )
        rows.append(
            [
                InlineKeyboardButton("👤 Miembros", callback_data="menu:members"),
                InlineKeyboardButton("🔔 Modo aviso", callback_data="menu:rmode"),
            ]
        )
    if is_superadmin:
        rows.append([InlineKeyboardButton("🛠️ Panel admin", callback_data="menu:admin")])
    return InlineKeyboardMarkup(rows)


def build_user_tasks_keyboard(tasks: list[Task]) -> InlineKeyboardMarkup:
    """One toggle button per task for the private 'Mis tareas' view."""
    rows = []
    for task in tasks:
        # In this view, completion is per the current user; caller passes already-filtered tasks.
        done = task.assignments and all(a.completed_at for a in task.assignments)
        label = f"{'✅' if done else '⬜'} #{task.id} {task.title[:25]}"
        rows.append([InlineKeyboardButton(label, callback_data=f"utask:{task.id}")])
    rows.append([_BACK_HOME])
    return InlineKeyboardMarkup(rows)


def build_task_manage_list(tasks: list[Task]) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(f"#{t.id} {t.title[:30]}", callback_data=f"tsel:{t.id}")]
        for t in tasks
    ]
    rows.append([_BACK_HOME])
    return InlineKeyboardMarkup(rows)


def build_task_panel(task_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("🔒 Cerrar", callback_data=f"close:{task_id}"),
                InlineKeyboardButton("🗑️ Eliminar", callback_data=f"deltask:{task_id}"),
            ],
            [InlineKeyboardButton("⏰ Recordatorio", callback_data=f"trem:{task_id}")],
            [InlineKeyboardButton("⬅️ Tareas", callback_data="menu:tasksmgr")],
        ]
    )


# Preset reminder configs: (label, lead_hours, count). count=0 → sin aviso.
_REMINDER_PRESETS = [
    ("🔕 Sin aviso", 0, 0),
    ("1 aviso · 24h antes", 24, 1),
    ("2 avisos · 2 días", 48, 2),
    ("3 avisos · 3 días", 72, 3),
]


def build_reminder_preset_keyboard(prefix: str, task_id: int | None = None) -> InlineKeyboardMarkup:
    """Reminder presets. prefix='nrem' (new task) or 'tremset' (existing task).
    For 'tremset' the task_id is embedded: tremset:<id>:<lead>:<count>.
    For 'nrem' the callback is nrem:<lead>:<count>.
    """
    rows = []
    for label, lead, count in _REMINDER_PRESETS:
        if prefix == "tremset":
            data = f"tremset:{task_id}:{lead}:{count}"
        else:
            data = f"nrem:{lead}:{count}"
        rows.append([InlineKeyboardButton(label, callback_data=data)])
    custom = f"trem:{task_id}:custom" if prefix == "tremset" else "nrem:custom"
    rows.append([InlineKeyboardButton("✍️ Personalizado", callback_data=custom)])
    return InlineKeyboardMarkup(rows)


def build_date_preset_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("📅 Hoy", callback_data="dpre:today"),
                InlineKeyboardButton("Mañana", callback_data="dpre:tomorrow"),
            ],
            [
                InlineKeyboardButton("+7 días", callback_data="dpre:week"),
                InlineKeyboardButton("Sin fecha", callback_data="dpre:none"),
            ],
            [InlineKeyboardButton("✍️ Otra fecha", callback_data="dpre:custom")],
        ]
    )


def build_register_keyboard(group_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("✅ Registrarme", callback_data=f"reg:{group_id}")]]
    )


def build_member_manage_keyboard(members: list, group_id: int) -> InlineKeyboardMarkup:
    rows = []
    for m in members:
        handle = f"@{m.user.username}" if m.user.username else m.user.name
        tag = " (admin)" if m.is_group_admin else ""
        rows.append(
            [
                InlineKeyboardButton(
                    f"➖ {handle}{tag}", callback_data=f"memrm:{group_id}:{m.user_id}"
                )
            ]
        )
    rows.append([_BACK_HOME])
    return InlineKeyboardMarkup(rows)


def build_superadmin_panel() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("✅ Aprobar usuarios", callback_data="sa:pending"),
                InlineKeyboardButton("👥 Grupos", callback_data="sa:groups"),
            ],
            [InlineKeyboardButton("📌 Reenviar registro", callback_data="sa:reg")],
            [_BACK_HOME],
        ]
    )


def build_pending_users_keyboard(users: list) -> InlineKeyboardMarkup:
    rows = []
    for u in users:
        handle = f"@{u.username}" if u.username else u.name
        rows.append(
            [
                InlineKeyboardButton(f"✅ {handle}", callback_data=f"sapp:{u.telegram_id}"),
                InlineKeyboardButton("🚫", callback_data=f"sasp:{u.telegram_id}"),
            ]
        )
    rows.append([InlineKeyboardButton("⬅️ Panel", callback_data="menu:admin")])
    return InlineKeyboardMarkup(rows)


def build_group_pick_keyboard(groups: list, action_prefix: str) -> InlineKeyboardMarkup:
    """Generic group picker. Emits callbacks '<action_prefix>:<group_id>'."""
    rows = [
        [InlineKeyboardButton(g.name, callback_data=f"{action_prefix}:{g.id}")]
        for g in groups
    ]
    rows.append([_BACK_HOME])
    return InlineKeyboardMarkup(rows)
