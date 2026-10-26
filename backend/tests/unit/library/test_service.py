from __future__ import annotations

import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession
from src.modules.library.exceptions import LibraryEmptySync, LibraryOrderNotFound
from src.modules.library.models import LibraryOrder
from src.modules.library.schemas import SyncResult
from src.modules.library.service import LibraryService

from tests.unit.library.conftest import WriteOrder


async def test_sync_inserts_new_entries(
    tmp_path: Path, write_order: WriteOrder, library_service: LibraryService
) -> None:
    write_order(tmp_path, "a.yaml", slug="a-one")
    write_order(tmp_path, "b.yaml", slug="b-one")

    result = await library_service.sync(tmp_path)

    assert result == SyncResult(inserted=2, updated=0, unchanged=0, deactivated=0)
    assert len(await library_service.list_active()) == 2


PAST = datetime(2000, 1, 1, tzinfo=UTC)


async def _force_past(db_session: AsyncSession) -> None:
    await db_session.execute(update(LibraryOrder).values(updated_at=PAST))
    await db_session.flush()


async def test_sync_is_idempotent_and_does_not_touch_unchanged_rows(
    tmp_path: Path,
    write_order: WriteOrder,
    library_service: LibraryService,
    db_session: AsyncSession,
) -> None:
    write_order(tmp_path)
    await library_service.sync(tmp_path)
    await _force_past(db_session)

    result = await library_service.sync(tmp_path)

    assert result == SyncResult(inserted=0, updated=0, unchanged=1, deactivated=0)
    [order] = await library_service.list_active()
    await db_session.refresh(order)
    assert order.updated_at == PAST


async def test_sync_updates_changed_entry(
    tmp_path: Path,
    write_order: WriteOrder,
    library_service: LibraryService,
    db_session: AsyncSession,
) -> None:
    write_order(tmp_path)
    await library_service.sync(tmp_path)
    await _force_past(db_session)
    write_order(tmp_path, deadline_days=9)

    result = await library_service.sync(tmp_path)

    assert result == SyncResult(inserted=0, updated=1, unchanged=0, deactivated=0)
    [order] = await library_service.list_active()
    assert order.deadline_days == 9
    assert order.updated_at > PAST


async def test_sync_deactivates_removed_entries_without_deleting(
    tmp_path: Path, write_order: WriteOrder, library_service: LibraryService
) -> None:
    keep = write_order(tmp_path, "a.yaml", slug="a-one")
    gone = write_order(tmp_path, "b.yaml", slug="b-one")
    await library_service.sync(tmp_path)
    [order_b] = [o for o in await library_service.list_active() if o.slug == "b-one"]
    gone.unlink()

    result = await library_service.sync(tmp_path)

    assert result == SyncResult(inserted=0, updated=0, unchanged=1, deactivated=1)
    assert [o.slug for o in await library_service.list_active()] == ["a-one"]
    assert (await library_service.get(order_b.id)).active is False
    assert keep.exists()
    repeat = await library_service.sync(tmp_path)
    assert repeat == SyncResult(inserted=0, updated=0, unchanged=1, deactivated=0)


async def test_sync_reactivates_returning_entry(
    tmp_path: Path, write_order: WriteOrder, library_service: LibraryService
) -> None:
    path = write_order(tmp_path)
    await library_service.sync(tmp_path)
    path.unlink()
    await library_service.sync(tmp_path, allow_empty=True)
    write_order(tmp_path)

    result = await library_service.sync(tmp_path)

    assert result == SyncResult(inserted=0, updated=1, unchanged=0, deactivated=0)
    assert len(await library_service.list_active()) == 1


async def test_sync_does_not_touch_database_on_validation_error(
    tmp_path: Path, write_order: WriteOrder, library_service: LibraryService
) -> None:
    write_order(tmp_path, "a.yaml", slug="a-one")
    await library_service.sync(tmp_path)
    write_order(tmp_path, "b.yaml", slug="b-one", gotchas=[])

    with pytest.raises(Exception, match="b.yaml"):
        await library_service.sync(tmp_path)

    assert [o.slug for o in await library_service.list_active()] == ["a-one"]


async def test_get_returns_order(
    tmp_path: Path, write_order: WriteOrder, library_service: LibraryService
) -> None:
    write_order(tmp_path)
    await library_service.sync(tmp_path)
    [listed] = await library_service.list_active()

    order = await library_service.get(listed.id)

    assert order.slug == "landing-page-bakery"
    assert order.checklist[0]["id"] == "has-title"
    assert order.gotchas == ["Client forgets to send the logo"]


async def test_get_missing_raises_not_found(library_service: LibraryService) -> None:
    with pytest.raises(LibraryOrderNotFound):
        await library_service.get(uuid.uuid4())


async def test_sync_empty_dir_with_active_rows_raises_and_keeps_rows(
    tmp_path: Path, write_order: WriteOrder, library_service: LibraryService
) -> None:
    source = tmp_path / "src"
    source.mkdir()
    write_order(source)
    await library_service.sync(source)
    empty = tmp_path / "empty"
    empty.mkdir()
    (empty / ".gitkeep").touch()

    with pytest.raises(LibraryEmptySync):
        await library_service.sync(empty)

    assert len(await library_service.list_active()) == 1


async def test_sync_allow_empty_deactivates_and_reports_count(
    tmp_path: Path, write_order: WriteOrder, library_service: LibraryService
) -> None:
    source = tmp_path / "src"
    source.mkdir()
    write_order(source, "a.yaml", slug="a-one")
    write_order(source, "b.yaml", slug="b-one")
    await library_service.sync(source)
    empty = tmp_path / "empty"
    empty.mkdir()

    result = await library_service.sync(empty, allow_empty=True)

    assert result == SyncResult(inserted=0, updated=0, unchanged=0, deactivated=2)
    assert await library_service.list_active() == []


async def test_sync_empty_dir_without_active_rows_is_fine(
    tmp_path: Path, library_service: LibraryService
) -> None:
    result = await library_service.sync(tmp_path)

    assert result == SyncResult(inserted=0, updated=0, unchanged=0, deactivated=0)
