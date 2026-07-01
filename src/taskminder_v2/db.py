from __future__ import annotations

from contextlib import contextmanager
from typing import Generator

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from .config import settings
from .models import Base

_engine = None
_SessionLocal = None


def init_db() -> None:
    global _engine, _SessionLocal
    _engine = create_engine(settings.database_url, echo=False)
    _SessionLocal = sessionmaker(bind=_engine, expire_on_commit=False)
    Base.metadata.create_all(_engine)
    with _engine.connect() as conn:
        conn.execute(text("ALTER TABLE tasks ADD COLUMN IF NOT EXISTS reminder_lead_hours INTEGER"))
        conn.execute(text("ALTER TABLE tasks ADD COLUMN IF NOT EXISTS reminder_total INTEGER NOT NULL DEFAULT 1"))
        conn.execute(text("ALTER TABLE tasks ADD COLUMN IF NOT EXISTS reminders_sent INTEGER NOT NULL DEFAULT 0"))
        conn.commit()


@contextmanager
def get_session() -> Generator[Session, None, None]:
    if _SessionLocal is None:
        raise RuntimeError("Call init_db() first")
    session: Session = _SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
