from __future__ import annotations

import asyncio

from alembic import context
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine
from src.core.config import settings
from src.core.jobs import models as jobs_models  # noqa: F401  # pyright: ignore[reportUnusedImport]
from src.core.models import Base
from src.modules.chat import models as chat_models  # noqa: F401  # pyright: ignore[reportUnusedImport]
from src.modules.library import models as library_models  # noqa: F401  # pyright: ignore[reportUnusedImport]
from src.modules.notifications import models as notifications_models  # noqa: F401  # pyright: ignore[reportUnusedImport]
from src.modules.orders import models as orders_models  # noqa: F401  # pyright: ignore[reportUnusedImport]
from src.modules.portfolio import models as portfolio_models  # noqa: F401  # pyright: ignore[reportUnusedImport]
from src.modules.profiles import models as profiles_models  # noqa: F401  # pyright: ignore[reportUnusedImport]
from src.modules.review import models as review_models  # noqa: F401  # pyright: ignore[reportUnusedImport]
from src.modules.subscriptions import models as subscriptions_models  # noqa: F401  # pyright: ignore[reportUnusedImport]
from src.modules.users import models as users_models  # noqa: F401  # pyright: ignore[reportUnusedImport]

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=settings.database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    engine = create_async_engine(settings.database_url)
    async with engine.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
