from __future__ import annotations

import uuid

from beartype import beartype
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.library.models import LibraryOrder


@beartype
class LibraryRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, library_order_id: uuid.UUID) -> LibraryOrder | None:
        return await self.session.get(LibraryOrder, library_order_id)

    async def list_active(self) -> list[LibraryOrder]:
        statement = select(LibraryOrder).where(LibraryOrder.active.is_(True))
        return list((await self.session.scalars(statement.order_by(LibraryOrder.slug))).all())

    async def count_active(self) -> int:
        statement = (
            select(func.count()).select_from(LibraryOrder).where(LibraryOrder.active.is_(True))
        )
        return int(await self.session.scalar(statement) or 0)

    async def list_by_slugs(self, slugs: list[str]) -> list[LibraryOrder]:
        statement = select(LibraryOrder).where(LibraryOrder.slug.in_(slugs))
        return list((await self.session.scalars(statement)).all())

    async def upsert(self, slug: str, values: dict[str, object]) -> LibraryOrder:
        statement = (
            insert(LibraryOrder)
            .values(slug=slug, active=True, **values)
            .on_conflict_do_update(
                index_elements=[LibraryOrder.slug],
                set_=values | {"active": True, "updated_at": func.now()},
            )
            .returning(LibraryOrder)
            .execution_options(populate_existing=True)
        )
        order = (await self.session.scalars(statement)).one()
        await self.session.flush()
        return order

    async def deactivate_missing(self, keep_slugs: list[str]) -> int:
        statement = (
            update(LibraryOrder)
            .where(LibraryOrder.active.is_(True), LibraryOrder.slug.not_in(keep_slugs))
            .values(active=False, updated_at=func.now())
            .returning(LibraryOrder.id)
            .execution_options(synchronize_session="fetch")
        )
        deactivated = len((await self.session.scalars(statement)).all())
        await self.session.flush()
        return deactivated
