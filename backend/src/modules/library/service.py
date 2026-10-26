from __future__ import annotations

import uuid
from pathlib import Path

from beartype import beartype
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.library.exceptions import LibraryEmptySync, LibraryOrderNotFound
from src.modules.library.loader import LibraryLoader
from src.modules.library.models import LibraryOrder
from src.modules.library.repository import LibraryRepository
from src.modules.library.schemas import LibraryOrderCreate, SyncResult


def _column_values(data: LibraryOrderCreate) -> dict[str, object]:
    dumped = data.model_dump(exclude={"slug", "checklist"})
    dumped["checklist"] = [item.model_dump(mode="json") for item in data.checklist]
    return dumped


def _is_unchanged(existing: LibraryOrder, values: dict[str, object]) -> bool:
    return existing.active and all(getattr(existing, field) == values[field] for field in values)


@beartype
class LibraryService:
    def __init__(
        self,
        session: AsyncSession,
        repository: LibraryRepository,
        loader: LibraryLoader | None = None,
    ) -> None:
        self.session = session
        self.repository = repository
        self.loader = loader or LibraryLoader()

    async def get(self, library_order_id: uuid.UUID) -> LibraryOrder:
        order = await self.repository.get(library_order_id)
        if order is None:
            raise LibraryOrderNotFound()
        return order

    async def list_active(self) -> list[LibraryOrder]:
        return await self.repository.list_active()

    async def sync(self, path: Path, *, allow_empty: bool = False) -> SyncResult:
        entries = self.loader.load_dir(path)
        if not entries and not allow_empty and await self.repository.count_active() > 0:
            raise LibraryEmptySync(str(path))
        slugs = [entry.slug for entry in entries]
        existing = {o.slug: o for o in await self.repository.list_by_slugs(slugs)}
        inserted = updated = unchanged = 0
        for entry in entries:
            values = _column_values(entry)
            current = existing.get(entry.slug)
            if current is None:
                inserted += 1
            elif _is_unchanged(current, values):
                unchanged += 1
                continue
            else:
                updated += 1
            await self.repository.upsert(entry.slug, values)
        deactivated = await self.repository.deactivate_missing(slugs)
        await self.session.commit()
        return SyncResult(
            inserted=inserted, updated=updated, unchanged=unchanged, deactivated=deactivated
        )
