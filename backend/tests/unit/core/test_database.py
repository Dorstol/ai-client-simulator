from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from src.core.database import engine, session_factory
from src.core.models import Base


async def test_db_session_executes_query(db_session: AsyncSession) -> None:
    result = await db_session.execute(text("SELECT 1"))

    assert result.scalar_one() == 1


def test_base_metadata_has_naming_convention() -> None:
    assert Base.metadata.naming_convention.get("pk") == "pk_%(table_name)s"


def test_session_factory_keeps_loaded_objects_usable_after_commit() -> None:
    assert session_factory.kw["expire_on_commit"] is False


def test_engine_keeps_bound_parameters_out_of_logs_and_errors() -> None:
    # Parameters carry chat text, tokens and emails.
    assert engine.sync_engine.hide_parameters is True
