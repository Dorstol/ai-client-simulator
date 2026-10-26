from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from src.core.database import session_factory
from src.core.models import Base


async def test_db_session_executes_query(db_session: AsyncSession) -> None:
    result = await db_session.execute(text("SELECT 1"))

    assert result.scalar_one() == 1


def test_base_metadata_has_naming_convention() -> None:
    assert Base.metadata.naming_convention.get("pk") == "pk_%(table_name)s"


def test_session_factory_keeps_loaded_objects_usable_after_commit() -> None:
    assert session_factory.kw["expire_on_commit"] is False
