from __future__ import annotations

import uuid
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from src.modules.library.exceptions import LibraryOrderNotFound
from src.modules.library.schemas import SyncResult
from src.modules.library.service import LibraryService

from tests.unit.library.conftest import WriteOrder


async def test_sync_inserts_new_entries(
    tmp_path: Path, write_order: WriteOrder, library_service: LibraryService
) -> None:
    write_order(tmp_path, "a.yaml", slug="a-one")
    write_order(tmp_path, "b.yaml", slug="b-one")

    result = await library_service.sync(tmp_path)

    assert result == SyncResult(inserted=2, updated=0, unchanged=0)
    assert len(await library_service.list_active()) == 2


async def test_sync_is_idempotent(
    tmp_path: Path,
    write_order: WriteOrder,
    library_service: LibraryService,
    db_session: AsyncSession,
) -> None:
    write_order(tmp_path)
    await library_service.sync(tmp_path)
    [before] = await library_service.list_active()
    updated_at = before.updated_at

    result = await library_service.sync(tmp_path)

    assert result == SyncResult(inserted=0, updated=0, unchanged=1)
    await db_session.refresh(before)
    assert before.updated_at == updated_at


async def test_sync_updates_changed_entry(
    tmp_path: Path, write_order: WriteOrder, library_service: LibraryService
) -> None:
    write_order(tmp_path)
    await library_service.sync(tmp_path)
    write_order(tmp_path, deadline_days=9)

    result = await library_service.sync(tmp_path)

    assert result == SyncResult(inserted=0, updated=1, unchanged=0)
    [order] = await library_service.list_active()
    assert order.deadline_days == 9


async def test_sync_deactivates_removed_entries_without_deleting(
    tmp_path: Path, write_order: WriteOrder, library_service: LibraryService
) -> None:
    keep = write_order(tmp_path, "a.yaml", slug="a-one")
    gone = write_order(tmp_path, "b.yaml", slug="b-one")
    await library_service.sync(tmp_path)
    [order_b] = [o for o in await library_service.list_active() if o.slug == "b-one"]
    gone.unlink()

    result = await library_service.sync(tmp_path)

    assert result == SyncResult(inserted=0, updated=0, unchanged=1)
    assert [o.slug for o in await library_service.list_active()] == ["a-one"]
    assert (await library_service.get(order_b.id)).active is False
    assert keep.exists()


async def test_sync_reactivates_returning_entry(
    tmp_path: Path, write_order: WriteOrder, library_service: LibraryService
) -> None:
    path = write_order(tmp_path)
    await library_service.sync(tmp_path)
    path.unlink()
    await library_service.sync(tmp_path)
    write_order(tmp_path)

    result = await library_service.sync(tmp_path)

    assert result == SyncResult(inserted=0, updated=1, unchanged=0)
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
