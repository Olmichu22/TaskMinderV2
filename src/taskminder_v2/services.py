from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from .models import Group, GroupMember, ReminderMode, Task, TaskAssignment, TaskTemplate, TemplateAssignment, User, UserRole


# ── User ─────────────────────────────────────────────────────────────────────

def get_or_create_user(
    session: Session,
    telegram_id: int,
    name: str,
    username: str | None,
    bootstrap_admin_id: int,
) -> User:
    user = session.scalar(select(User).where(User.telegram_id == telegram_id))
    if user:
        user.name = name
        user.username = username
        return user
    role = UserRole.SUPER_ADMIN if telegram_id == bootstrap_admin_id else UserRole.USER
    is_approved = telegram_id == bootstrap_admin_id
    user = User(
        telegram_id=telegram_id,
        name=name,
        username=username,
        role=role,
        is_approved=is_approved,
    )
    session.add(user)
    session.flush()
    return user


def get_user_by_telegram_id(session: Session, telegram_id: int) -> User | None:
    return session.scalar(select(User).where(User.telegram_id == telegram_id))


def list_users(session: Session) -> list[User]:
    return list(session.scalars(select(User).order_by(User.created_at)))


def list_pending_users(session: Session) -> list[User]:
    """Users awaiting approval: not approved and not suspended."""
    return list(
        session.scalars(
            select(User)
            .where(User.is_approved == False, User.is_suspended == False)
            .order_by(User.created_at)
        )
    )


def approve_user(session: Session, user_id: int) -> User | None:
    user = session.get(User, user_id)
    if user:
        user.is_approved = True
        user.is_suspended = False
    return user


def suspend_user(session: Session, user_id: int) -> User | None:
    user = session.get(User, user_id)
    if user:
        user.is_suspended = True
    return user


def set_user_role(session: Session, user_id: int, role: UserRole) -> User | None:
    user = session.get(User, user_id)
    if user:
        user.role = role
    return user


# ── Group ─────────────────────────────────────────────────────────────────────

def create_group(session: Session, name: str, telegram_chat_id: int | None = None) -> Group:
    group = Group(name=name, telegram_chat_id=telegram_chat_id)
    session.add(group)
    session.flush()
    return group


def get_group_by_chat_id(session: Session, telegram_chat_id: int) -> Group | None:
    return session.scalar(select(Group).where(Group.telegram_chat_id == telegram_chat_id))


def get_group_by_id(session: Session, group_id: int) -> Group | None:
    return session.get(Group, group_id)


def find_group_by_name(session: Session, name: str) -> Group | None:
    """Case-insensitive exact match, then prefix match. Returns None if 0 or >1 results."""
    exact = session.scalar(
        select(Group).where(func.lower(Group.name) == name.strip().lower())
    )
    if exact:
        return exact
    pattern = f"{name.strip().lower()}%"
    matches = list(session.scalars(
        select(Group).where(func.lower(Group.name).like(pattern))
    ))
    return matches[0] if len(matches) == 1 else None


def list_groups(session: Session) -> list[Group]:
    return list(session.scalars(select(Group).order_by(Group.name)))


def link_group_chat(session: Session, group_id: int, telegram_chat_id: int) -> Group | None:
    group = session.get(Group, group_id)
    if group:
        group.telegram_chat_id = telegram_chat_id
    return group


def set_pinned_message(session: Session, group_id: int, message_id: int) -> None:
    group = session.get(Group, group_id)
    if group:
        group.pinned_message_id = message_id


def set_reminder_mode(session: Session, group_id: int, mode: ReminderMode) -> Group | None:
    group = session.get(Group, group_id)
    if group:
        group.reminder_mode = mode
    return group


# ── GroupMember ───────────────────────────────────────────────────────────────

def add_member(
    session: Session, group_id: int, user_id: int, is_group_admin: bool = False
) -> GroupMember:
    existing = session.scalar(
        select(GroupMember).where(
            GroupMember.group_id == group_id, GroupMember.user_id == user_id
        )
    )
    if existing:
        existing.is_group_admin = is_group_admin
        return existing
    member = GroupMember(group_id=group_id, user_id=user_id, is_group_admin=is_group_admin)
    session.add(member)
    session.flush()
    return member


def remove_member(session: Session, group_id: int, user_id: int) -> bool:
    member = session.scalar(
        select(GroupMember).where(
            GroupMember.group_id == group_id, GroupMember.user_id == user_id
        )
    )
    if member:
        session.delete(member)
        return True
    return False


def set_group_admin(
    session: Session, group_id: int, user_id: int, is_admin: bool
) -> GroupMember | None:
    member = session.scalar(
        select(GroupMember).where(
            GroupMember.group_id == group_id, GroupMember.user_id == user_id
        )
    )
    if member:
        member.is_group_admin = is_admin
    return member


def list_members(session: Session, group_id: int) -> list[GroupMember]:
    return list(
        session.scalars(
            select(GroupMember)
            .where(GroupMember.group_id == group_id)
            .options(selectinload(GroupMember.user))
        )
    )


def get_user_groups(session: Session, user_id: int) -> list[GroupMember]:
    return list(
        session.scalars(
            select(GroupMember)
            .where(GroupMember.user_id == user_id)
            .options(selectinload(GroupMember.group))
        )
    )


def is_group_admin(session: Session, user_id: int, group_id: int) -> bool:
    member = session.scalar(
        select(GroupMember).where(
            GroupMember.user_id == user_id, GroupMember.group_id == group_id
        )
    )
    return member is not None and member.is_group_admin


def get_admin_groups(session: Session, user_id: int) -> list[Group]:
    memberships = list(
        session.scalars(
            select(GroupMember)
            .where(GroupMember.user_id == user_id, GroupMember.is_group_admin == True)
            .options(selectinload(GroupMember.group))
        )
    )
    return [m.group for m in memberships]


# ── Task ──────────────────────────────────────────────────────────────────────

def create_task(
    session: Session,
    group_id: int,
    created_by: int,
    title: str,
    description: str | None,
    due_date: datetime | None,
    assignee_ids: list[int],
) -> Task:
    task = Task(
        group_id=group_id,
        created_by=created_by,
        title=title,
        description=description,
        due_date=due_date,
    )
    session.add(task)
    session.flush()
    for uid in assignee_ids:
        session.add(TaskAssignment(task_id=task.id, user_id=uid))
    session.flush()
    return task


def get_task(session: Session, task_id: int) -> Task | None:
    return session.scalar(
        select(Task)
        .where(Task.id == task_id)
        .options(selectinload(Task.assignments).selectinload(TaskAssignment.user))
    )


def list_group_tasks(session: Session, group_id: int, include_closed: bool = False) -> list[Task]:
    q = select(Task).where(Task.group_id == group_id)
    if not include_closed:
        q = q.where(Task.is_closed == False)
    q = q.options(selectinload(Task.assignments).selectinload(TaskAssignment.user))
    q = q.order_by(Task.due_date.asc().nullslast(), Task.created_at.asc())
    return list(session.scalars(q))


def list_user_tasks(session: Session, user_id: int) -> list[Task]:
    return list(
        session.scalars(
            select(Task)
            .join(TaskAssignment, TaskAssignment.task_id == Task.id)
            .where(TaskAssignment.user_id == user_id, Task.is_closed == False)
            .options(
                selectinload(Task.assignments).selectinload(TaskAssignment.user),
                selectinload(Task.group),
            )
            .order_by(Task.due_date.asc().nullslast())
        )
    )


def close_task(session: Session, task_id: int) -> Task | None:
    task = session.get(Task, task_id)
    if task:
        task.is_closed = True
    return task


def delete_task(session: Session, task_id: int) -> bool:
    task = session.get(Task, task_id)
    if task:
        session.delete(task)
        return True
    return False


# ── TaskAssignment ────────────────────────────────────────────────────────────

def toggle_assignment_completion(
    session: Session, task_id: int, user_id: int
) -> TaskAssignment | None:
    assignment = session.scalar(
        select(TaskAssignment).where(
            TaskAssignment.task_id == task_id, TaskAssignment.user_id == user_id
        )
    )
    if not assignment:
        return None
    assignment.completed_at = None if assignment.completed_at else datetime.utcnow()
    return assignment


def get_pending_reminder_tasks(session: Session) -> list[Task]:
    """Non-closed tasks with a due_date that still have reminders left to send."""
    return list(
        session.scalars(
            select(Task)
            .where(
                Task.is_closed == False,
                Task.due_date != None,
                Task.reminders_sent < Task.reminder_total,
            )
            .options(
                selectinload(Task.assignments).selectinload(TaskAssignment.user),
                selectinload(Task.group),
            )
        )
    )


def set_task_reminder_config(
    session: Session, task_id: int, lead_hours: int, total: int
) -> Task | None:
    task = session.get(Task, task_id)
    if task:
        task.reminder_lead_hours = lead_hours
        task.reminder_total = total
        task.reminders_sent = 0
        task.reminder_sent_at = None
    return task


def record_reminder_sent(session: Session, task_id: int) -> None:
    task = session.get(Task, task_id)
    if task:
        task.reminders_sent += 1
        task.reminder_sent_at = datetime.utcnow()
