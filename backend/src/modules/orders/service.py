from __future__ import annotations

import uuid
from datetime import datetime
from typing import NoReturn

from beartype import beartype
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import settings
from src.modules.library.service import LibraryService
from src.modules.orders.brief_renderer import BriefRenderer, order_seed
from src.modules.orders.exceptions import (
    FailReasonRequired,
    InvalidOrderTransition,
    LibraryOrderUnavailable,
    OrderAlreadyTaken,
    OrderNotFound,
    ParallelOrderLimitReached,
    ProfileRequired,
)
from src.modules.orders.models import ALLOWED_TRANSITIONS, FailReason, Order, OrderStatus
from src.modules.orders.repository import OrderRepository
from src.modules.profiles.service import ProfileService

UNIQUE_CONSTRAINT = "uq_orders_user_id"


def _ensure_allowed(source: OrderStatus, target: OrderStatus) -> None:
    if target not in ALLOWED_TRANSITIONS[source]:
        raise InvalidOrderTransition(source.value, target.value)


@beartype
class OrderService:
    def __init__(
        self,
        session: AsyncSession,
        repository: OrderRepository,
        library_service: LibraryService,
        profile_service: ProfileService,
        renderer: BriefRenderer | None = None,
    ) -> None:
        self.session = session
        self.repository = repository
        self.library_service = library_service
        self.profile_service = profile_service
        self.renderer = renderer or BriefRenderer()

    async def apply(
        self, user_id: uuid.UUID, library_order_id: uuid.UUID, *, now: datetime
    ) -> Order:
        entry = await self.library_service.get(library_order_id)
        if not entry.active:
            raise LibraryOrderUnavailable()
        if await self.profile_service.get(user_id) is None:
            raise ProfileRequired()
        seed = order_seed(user_id, library_order_id)
        limit = settings.max_parallel_orders
        await self.repository.acquire_user_lock(user_id)
        if await self.repository.count_active(user_id) >= limit:
            raise ParallelOrderLimitReached(limit)
        try:
            # The savepoint keeps the caller's transaction usable after a unique violation.
            async with self.session.begin_nested():
                order = await self.repository.create(
                    user_id=user_id,
                    library_order_id=library_order_id,
                    client_name=self.renderer.pick_client_name(seed),
                    title=self.renderer.render(entry.title_template, entry.placeholders, seed),
                    brief=self.renderer.render(entry.brief_template, entry.placeholders, seed),
                    created_at=now,
                )
        except IntegrityError as exc:
            if UNIQUE_CONSTRAINT in str(exc.orig):
                raise OrderAlreadyTaken() from exc
            raise
        await self.session.commit()
        return order

    async def get(self, order_id: uuid.UUID, user_id: uuid.UUID) -> Order:
        order = await self.repository.get_for_user(order_id, user_id)
        if order is None:
            raise OrderNotFound()
        return order

    async def list_for_user(self, user_id: uuid.UUID) -> list[Order]:
        return await self.repository.list_for_user(user_id)

    async def taken_library_ids(self, user_id: uuid.UUID) -> set[uuid.UUID]:
        return await self.repository.taken_library_ids(user_id)

    async def count_applications(
        self, user_id: uuid.UUID, month_start: datetime, month_end: datetime
    ) -> int:
        return await self.repository.count_created_between(user_id, month_start, month_end)

    async def transition(
        self, order_id: uuid.UUID, to: OrderStatus, *, fail_reason: FailReason | None = None
    ) -> Order:
        order = await self.repository.get(order_id)
        if order is None:
            raise OrderNotFound()
        _ensure_allowed(order.status, to)
        if to == OrderStatus.FAILED and fail_reason is None:
            raise FailReasonRequired()
        updated = await self.repository.set_status(order_id, order.status, to, fail_reason)
        if updated is None:
            await self._raise_stale(order_id, to)
        await self.session.commit()
        return updated

    async def _raise_stale(self, order_id: uuid.UUID, to: OrderStatus) -> NoReturn:
        current = await self.repository.get(order_id)
        if current is None:
            raise OrderNotFound()
        raise InvalidOrderTransition(current.status.value, to.value)

    async def record_terms(
        self,
        order_id: uuid.UUID,
        user_id: uuid.UUID,
        *,
        price_cents: int,
        deadline_days: int,
        scope: str,
    ) -> Order:
        order = await self.get(order_id, user_id)
        if order.status != OrderStatus.AGREED:
            _ensure_allowed(order.status, OrderStatus.AGREED)
        updated = await self.repository.set_terms(
            order_id,
            {OrderStatus.NEGOTIATING, OrderStatus.AGREED},
            price_cents,
            deadline_days,
            scope,
        )
        if updated is None:
            await self._raise_stale(order_id, OrderStatus.AGREED)
        await self.session.commit()
        return updated
