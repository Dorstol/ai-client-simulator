from __future__ import annotations

import uuid
from datetime import datetime

from beartype import beartype
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.orders.models import ACTIVE_STATUSES, FailReason, Order, OrderStatus


@beartype
class OrderRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(
        self,
        *,
        user_id: uuid.UUID,
        library_order_id: uuid.UUID,
        client_name: str,
        title: str,
        brief: str,
        created_at: datetime,
    ) -> Order:
        order = Order(
            user_id=user_id,
            library_order_id=library_order_id,
            status=OrderStatus.APPLIED,
            client_name=client_name,
            title=title,
            brief=brief,
            created_at=created_at,
        )
        self.session.add(order)
        await self.session.flush()
        return order

    async def get(self, order_id: uuid.UUID) -> Order | None:
        return await self.session.get(Order, order_id)

    async def get_for_user(self, order_id: uuid.UUID, user_id: uuid.UUID) -> Order | None:
        statement = select(Order).where(Order.id == order_id, Order.user_id == user_id)
        return await self.session.scalar(statement)

    async def list_for_user(self, user_id: uuid.UUID) -> list[Order]:
        statement = select(Order).where(Order.user_id == user_id).order_by(Order.created_at.desc())
        return list((await self.session.scalars(statement)).all())

    async def taken_library_ids(self, user_id: uuid.UUID) -> set[uuid.UUID]:
        statement = select(Order.library_order_id).where(Order.user_id == user_id)
        return set((await self.session.scalars(statement)).all())

    async def count_active(self, user_id: uuid.UUID) -> int:
        statement = (
            select(func.count())
            .select_from(Order)
            .where(Order.user_id == user_id, Order.status.in_(ACTIVE_STATUSES))
        )
        return int(await self.session.scalar(statement) or 0)

    async def count_created_between(
        self, user_id: uuid.UUID, start: datetime, end: datetime
    ) -> int:
        statement = (
            select(func.count())
            .select_from(Order)
            .where(Order.user_id == user_id, Order.created_at >= start, Order.created_at < end)
        )
        return int(await self.session.scalar(statement) or 0)

    async def set_status(
        self, order_id: uuid.UUID, status: OrderStatus, fail_reason: FailReason | None
    ) -> Order:
        values: dict[str, object] = {"status": status}
        if fail_reason is not None:
            values["fail_reason"] = fail_reason
        return await self._update(order_id, values)

    async def set_terms(
        self,
        order_id: uuid.UUID,
        status: OrderStatus,
        price_cents: int,
        deadline_days: int,
        scope: str,
    ) -> Order:
        return await self._update(
            order_id,
            {
                "status": status,
                "agreed_price_cents": price_cents,
                "agreed_deadline_days": deadline_days,
                "agreed_scope": scope,
            },
        )

    async def _update(self, order_id: uuid.UUID, values: dict[str, object]) -> Order:
        statement = (
            update(Order)
            .where(Order.id == order_id)
            .values(**values, updated_at=func.now())
            .returning(Order)
            .execution_options(populate_existing=True)
        )
        order = (await self.session.scalars(statement)).one()
        await self.session.flush()
        return order
