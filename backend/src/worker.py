from __future__ import annotations

import asyncio
import logging

import src.modules.chat.processors  # noqa: F401  # pyright: ignore[reportUnusedImport]
import src.modules.lifecycle.processors  # noqa: F401  # pyright: ignore[reportUnusedImport]
import src.modules.notifications.processors  # noqa: F401  # pyright: ignore[reportUnusedImport]
import src.modules.portfolio.processors  # noqa: F401  # pyright: ignore[reportUnusedImport]
import src.modules.review.processors  # noqa: F401  # pyright: ignore[reportUnusedImport]
from src.core.config import settings
from src.core.database import session_factory
from src.core.jobs.worker import Worker
from src.modules.delivery.checker_runner import CheckerRunner
from src.modules.delivery.service import REVIEW_DELIVERY_JOB
from src.modules.delivery.url_guard import UrlGuard


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    settings.ensure_safe_to_run()
    # Logs CRITICAL when Chromium cannot start; the worker still runs the other jobs.
    await CheckerRunner(UrlGuard()).self_check()
    # A review holds its worker slot while it waits for a checker slot.
    review_limit = {REVIEW_DELIVERY_JOB: settings.checker_max_concurrency}
    await Worker(session_factory, type_limits=review_limit).run_forever()


if __name__ == "__main__":
    asyncio.run(main())
