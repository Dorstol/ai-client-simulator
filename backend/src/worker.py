from __future__ import annotations

import asyncio
import logging

import src.modules.chat.processors  # noqa: F401  # pyright: ignore[reportUnusedImport]
import src.modules.lifecycle.processors  # noqa: F401  # pyright: ignore[reportUnusedImport]
import src.modules.notifications.processors  # noqa: F401  # pyright: ignore[reportUnusedImport]
import src.modules.portfolio.processors  # noqa: F401  # pyright: ignore[reportUnusedImport]
import src.modules.review.processors  # noqa: F401  # pyright: ignore[reportUnusedImport]
from src.core.database import session_factory
from src.core.jobs.worker import Worker


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    await Worker(session_factory).run_forever()


if __name__ == "__main__":
    asyncio.run(main())
