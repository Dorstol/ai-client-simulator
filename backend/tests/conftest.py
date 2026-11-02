from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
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


@pytest.fixture(scope="session")
async def test_engine() -> AsyncIterator[AsyncEngine]:
    admin = create_async_engine(
        settings.model_copy(update={"postgres_db": "postgres"}).database_url,
        isolation_level="AUTOCOMMIT",
    )
    async with admin.connect() as conn:
        exists = await conn.scalar(
            text("SELECT 1 FROM pg_database WHERE datname = :name"),
            {"name": settings.postgres_test_db},
        )
        if not exists:
            await conn.execute(text(f'CREATE DATABASE "{settings.postgres_test_db}"'))
    await admin.dispose()

    engine = create_async_engine(settings.test_database_url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


@pytest.fixture
async def db_session(test_engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    async with test_engine.connect() as connection:
        transaction = await connection.begin()
        session = AsyncSession(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
        )
        try:
            yield session
        finally:
            await session.close()
            await transaction.rollback()
