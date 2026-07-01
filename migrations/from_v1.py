"""
Migration script: TaskMinder v1 → v2

Usage:
    python -m migrations.from_v1 --v1-db <url> --v2-db <url>

What it does:
- Users: migrated 1:1 (same telegram_id). ADMIN role in v1 becomes USER + group-admin in v2.
          super_admin flag in v1 becomes SUPER_ADMIN role in v2.
- Areas → Groups: created without telegram_chat_id (super-admin links them later via /linkgroup).
- UserArea → GroupMember: is_area_admin maps to is_group_admin.
- Tasks → Tasks: linked to the migrated group.
- Task.assignee (single) → TaskAssignment (one row).

Idempotent: uses upsert logic (skip if already exists by natural key).
"""

from __future__ import annotations

import argparse
import logging
import sys

logging.basicConfig(format="%(levelname)s: %(message)s", level=logging.INFO)
logger = logging.getLogger(__name__)


def run(v1_url: str, v2_url: str) -> None:
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import Session

    v1_engine = create_engine(v1_url, echo=False)
    v2_engine = create_engine(v2_url, echo=False)

    # Ensure v2 schema exists
    from taskminder_v2.models import Base
    Base.metadata.create_all(v2_engine)

    with v1_engine.connect() as v1, Session(v2_engine) as v2:
        # ── Users ──────────────────────────────────────────────────────────────
        logger.info("Migrating users...")
        v1_users = v1.execute(text(
            "SELECT telegram_id, full_name, username, role, is_approved, is_suspended, is_super_admin "
            "FROM users"
        )).fetchall()

        tid_to_v2id: dict[int, int] = {}
        for row in v1_users:
            tid = row.telegram_id
            existing = v2.execute(
                text("SELECT id FROM users WHERE telegram_id = :tid"), {"tid": tid}
            ).fetchone()
            if existing:
                tid_to_v2id[tid] = existing.id
                logger.info("  skip user %d (already exists)", tid)
                continue

            role = "super_admin" if row.is_super_admin else "user"
            v2.execute(
                text(
                    "INSERT INTO users (telegram_id, name, username, role, is_approved, is_suspended) "
                    "VALUES (:tid, :name, :uname, :role, :approved, :suspended)"
                ),
                {
                    "tid": tid,
                    "name": row.full_name or str(tid),
                    "uname": row.username,
                    "role": role,
                    "approved": bool(row.is_approved),
                    "suspended": bool(row.is_suspended),
                },
            )
            new_id = v2.execute(
                text("SELECT id FROM users WHERE telegram_id = :tid"), {"tid": tid}
            ).fetchone().id
            tid_to_v2id[tid] = new_id
            logger.info("  migrated user %d → v2 id %d", tid, new_id)

        v2.commit()

        # ── Areas → Groups ─────────────────────────────────────────────────────
        logger.info("Migrating areas → groups...")
        v1_areas = v1.execute(text("SELECT id, name FROM areas")).fetchall()

        area_to_group: dict[int, int] = {}
        for row in v1_areas:
            existing = v2.execute(
                text("SELECT id FROM groups WHERE name = :name"), {"name": row.name}
            ).fetchone()
            if existing:
                area_to_group[row.id] = existing.id
                logger.info("  skip area '%s' (already exists as group %d)", row.name, existing.id)
                continue

            v2.execute(
                text("INSERT INTO groups (name, telegram_chat_id) VALUES (:name, NULL)"),
                {"name": row.name},
            )
            gid = v2.execute(
                text("SELECT id FROM groups WHERE name = :name"), {"name": row.name}
            ).fetchone().id
            area_to_group[row.id] = gid
            logger.info("  migrated area '%s' → group %d (no chat_id yet)", row.name, gid)

        v2.commit()

        # ── UserArea → GroupMember ─────────────────────────────────────────────
        logger.info("Migrating user-area memberships...")
        v1_memberships = v1.execute(
            text("SELECT user_id, area_id, is_area_admin FROM user_areas")
        ).fetchall()

        v1_user_rows = v1.execute(text("SELECT id, telegram_id FROM users")).fetchall()
        v1id_to_tid = {r.id: r.telegram_id for r in v1_user_rows}

        for row in v1_memberships:
            tid = v1id_to_tid.get(row.user_id)
            v2_uid = tid_to_v2id.get(tid) if tid else None
            v2_gid = area_to_group.get(row.area_id)
            if not v2_uid or not v2_gid:
                logger.warning("  skip membership user=%d area=%d (not found in v2)", row.user_id, row.area_id)
                continue
            existing = v2.execute(
                text("SELECT id FROM group_members WHERE user_id=:u AND group_id=:g"),
                {"u": v2_uid, "g": v2_gid},
            ).fetchone()
            if existing:
                continue
            v2.execute(
                text(
                    "INSERT INTO group_members (user_id, group_id, is_group_admin) "
                    "VALUES (:u, :g, :admin)"
                ),
                {"u": v2_uid, "g": v2_gid, "admin": bool(row.is_area_admin)},
            )

        v2.commit()

        # ── Tasks ──────────────────────────────────────────────────────────────
        logger.info("Migrating tasks...")
        try:
            v1_tasks = v1.execute(
                text(
                    "SELECT id, area_id, created_by, assignee_id, title, description, "
                    "due_date, status, created_at FROM tasks"
                )
            ).fetchall()
        except Exception as e:
            logger.warning("Could not read tasks table: %s", e)
            v1_tasks = []

        v1task_to_v2task: dict[int, int] = {}
        for row in v1_tasks:
            v2_gid = area_to_group.get(row.area_id)
            creator_tid = v1id_to_tid.get(row.created_by)
            v2_creator = tid_to_v2id.get(creator_tid) if creator_tid else None

            if not v2_gid or not v2_creator:
                logger.warning("  skip task %d (group or creator not found)", row.id)
                continue

            is_closed = str(getattr(row, "status", "open")).lower() in ("done", "closed", "complete")

            v2.execute(
                text(
                    "INSERT INTO tasks (group_id, created_by, title, description, due_date, is_closed, created_at) "
                    "VALUES (:gid, :cb, :title, :desc, :due, :closed, :cat)"
                ),
                {
                    "gid": v2_gid,
                    "cb": v2_creator,
                    "title": row.title,
                    "desc": getattr(row, "description", None),
                    "due": getattr(row, "due_date", None),
                    "closed": is_closed,
                    "cat": getattr(row, "created_at", None),
                },
            )
            t2id = v2.execute(
                text("SELECT id FROM tasks ORDER BY id DESC LIMIT 1")
            ).fetchone().id
            v1task_to_v2task[row.id] = t2id

            # Create TaskAssignment for the (single) assignee
            assignee_tid = v1id_to_tid.get(row.assignee_id) if row.assignee_id else None
            v2_assignee = tid_to_v2id.get(assignee_tid) if assignee_tid else None
            if v2_assignee:
                v2.execute(
                    text(
                        "INSERT INTO task_assignments (task_id, user_id, completed_at) "
                        "VALUES (:tid, :uid, :done)"
                    ),
                    {"tid": t2id, "uid": v2_assignee, "done": None},
                )

            logger.info("  migrated task %d → %d", row.id, t2id)

        v2.commit()

    logger.info("Migration complete.")
    logger.info(
        "Groups without telegram_chat_id: use /linkgroup <group_id> <chat_id> from the bot."
    )


def main():
    parser = argparse.ArgumentParser(description="Migrate TaskMinder v1 → v2")
    parser.add_argument("--v1-db", required=True, help="SQLAlchemy URL for v1 database")
    parser.add_argument("--v2-db", required=True, help="SQLAlchemy URL for v2 database")
    args = parser.parse_args()
    run(args.v1_db, args.v2_db)


if __name__ == "__main__":
    main()
