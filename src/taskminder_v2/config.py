from __future__ import annotations

import os
from dataclasses import dataclass, field

from dotenv import load_dotenv

load_dotenv()


@dataclass
class Settings:
    bot_token: str = field(default_factory=lambda: os.environ["BOT_TOKEN"])
    database_url: str = field(
        default_factory=lambda: os.getenv("DATABASE_URL", "sqlite:///taskminder_v2.db")
    )
    admin_telegram_id: int = field(
        default_factory=lambda: int(os.environ["ADMIN_TELEGRAM_ID"])
    )
    default_reminder_hours: int = field(
        default_factory=lambda: int(os.getenv("DEFAULT_REMINDER_HOURS", "12"))
    )
    tz: str = field(default_factory=lambda: os.getenv("TZ", "Europe/Madrid"))


settings = Settings()
