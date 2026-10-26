from __future__ import annotations

import asyncio
import sys
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import session_factory
from src.modules.library.exceptions import LibraryEmptySync, LibraryValidationError
from src.modules.library.repository import LibraryRepository
from src.modules.library.service import LibraryService

DEFAULT_PATH = Path(__file__).resolve().parents[2] / "library" / "orders"


async def main(
    argv: list[str],
    factory: Callable[[], AbstractAsyncContextManager[AsyncSession]] = session_factory,
) -> int:
    allow_empty = "--allow-empty" in argv
    positional = [arg for arg in argv if arg != "--allow-empty"]
    path = Path(positional[0]) if positional else DEFAULT_PATH
    async with factory() as session:
        service = LibraryService(session, LibraryRepository(session))
        try:
            result = await service.sync(path, allow_empty=allow_empty)
        except (LibraryValidationError, LibraryEmptySync) as exc:
            print(exc.message, file=sys.stderr)
            return 1
    print(
        f"inserted={result.inserted} updated={result.updated} "
        f"unchanged={result.unchanged} deactivated={result.deactivated}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
