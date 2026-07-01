from __future__ import annotations

from datetime import datetime, timezone

from .models import Group, Task, TaskAssignment, User


def _fmt_date(dt: datetime | None) -> str:
    if not dt:
        return ""
    return dt.strftime("%-d %b").lower()


def _is_overdue(dt: datetime | None) -> bool:
    if not dt:
        return False
    return dt.replace(tzinfo=None) < datetime.utcnow()


def render_pinned_message(group: Group, tasks: list[Task]) -> str:
    now_str = datetime.utcnow().strftime("%d/%m %H:%M")
    lines = [f"📋 *Tareas — {group.name}*", f"_Actualizado: {now_str} UTC_", ""]

    if not tasks:
        lines.append("_No hay tareas activas._")
        return "\n".join(lines)

    lines.append("━" * 20)
    for task in tasks:
        overdue = _is_overdue(task.due_date)
        date_str = f"  📅 {_fmt_date(task.due_date)}" if task.due_date else ""
        warn = " ⚠️" if overdue else ""
        lines.append(f"*{task.id}.* {task.title}{date_str}{warn}")

        if task.assignments:
            assignee_parts = []
            for a in task.assignments:
                tick = "✅" if a.completed_at else "⬜"
                handle = f"@{a.user.username}" if a.user.username else a.user.name
                assignee_parts.append(f"{tick} {handle}")
            lines.append("   " + "   ".join(assignee_parts))
        lines.append("")

    return "\n".join(lines).rstrip()


def render_task_list_private(tasks: list[Task], title: str = "Tareas") -> str:
    if not tasks:
        return f"*{title}*\n\n_No hay tareas._"
    lines = [f"*{title}*", ""]
    for task in tasks:
        group_name = task.group.name if task.group else "?"
        overdue = _is_overdue(task.due_date)
        date_str = f" · 📅 {_fmt_date(task.due_date)}" if task.due_date else ""
        warn = " ⚠️" if overdue else ""
        status = "✅" if task.is_closed else ("🔄" if all(a.completed_at for a in task.assignments) else "⬜")
        lines.append(f"{status} *#{task.id}* {task.title}{date_str}{warn}")
        lines.append(f"   _{group_name}_")
        if task.assignments:
            for a in task.assignments:
                tick = "✅" if a.completed_at else "⬜"
                handle = f"@{a.user.username}" if a.user.username else a.user.name
                lines.append(f"   {tick} {handle}")
        lines.append("")
    return "\n".join(lines).rstrip()


def render_user_list(users: list[User]) -> str:
    if not users:
        return "_Sin usuarios._"
    lines = []
    for u in users:
        role_tag = "👑" if u.role.value == "super_admin" else "👤"
        status = "✅" if u.is_approved and not u.is_suspended else ("🚫" if u.is_suspended else "⏳")
        handle = f"@{u.username}" if u.username else u.name
        lines.append(f"{status} {role_tag} *{handle}* (id: `{u.telegram_id}`)")
    return "\n".join(lines)


def render_group_list(groups: list[Group]) -> str:
    if not groups:
        return "_Sin grupos registrados._"
    lines = []
    for g in groups:
        linked = f"chat `{g.telegram_chat_id}`" if g.telegram_chat_id else "_sin vincular_"
        lines.append(f"• *{g.name}* (id: `{g.id}`) — {linked}")
    return "\n".join(lines)
