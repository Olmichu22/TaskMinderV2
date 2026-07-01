from __future__ import annotations

import logging

from .bot import build_application
from .config import settings
from .db import init_db

logging.basicConfig(
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)


def main() -> None:
    logger.info("Initialising database...")
    init_db()
    logger.info("Starting TaskMinder v2...")
    app = build_application(settings.bot_token)
    app.run_polling(
        drop_pending_updates=True,
        allowed_updates=["message", "callback_query", "my_chat_member"],
    )


if __name__ == "__main__":
    main()
