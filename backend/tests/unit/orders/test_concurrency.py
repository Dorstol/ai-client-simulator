from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from datetime import datetime

import pytest
from sqlalchemy import String, cast, delete, insert, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from src.core.config import settings
from src.core.jobs.models import Job
from src.core.jobs.repository import JobRepository
from src.core.jobs.service import JobService
from src.modules.library.models import LibraryOrder
from src.modules.library.repository import LibraryRepository
from src.modules.library.service import LibraryService
from src.modules.orders.exceptions import ParallelOrderLimitReached
from src.modules.orders.models import Order
from src.modules.orders.repository import OrderRepository
from src.modules.orders.service import OrderService
from src.modules.profiles.models import Grade, Profile, Specialty
from src.modules.profiles.repository import ProfileRepository
from src.modules.profiles.service import ProfileService
from src.modules.subscriptions.exceptions import QuotaExceeded
from src.modules.subscriptions.repository import SubscriptionRepository
from src.modules.subscriptions.service import QuotaService
from src.modules.users.models import User
from src.modules.users.repository import UserRepository

from tests.unit.orders.conftest import NOW


def _service(session: AsyncSession) -> OrderService:
    return OrderService(
        session,
        OrderRepository(session),
        LibraryService(session, LibraryRepository(session)),
        ProfileService(session, ProfileRepository(session)),
        JobService(session, JobRepository(session)),
        QuotaService(session, SubscriptionRepository(session)),
    )


@pytest.fixture
async def committed_world(
    test_engine: AsyncEngine,
) -> AsyncIterator[tuple[async_sessionmaker[AsyncSession], uuid.UUID, list[uuid.UUID]]]:
    # The shared db_session fixture wraps everything in one transaction, so two
    # simultaneous applies need their own committed rows and connections; cleaned up below.
    maker = async_sessionmaker(test_engine, expire_on_commit=False)
    slugs = [f"conc-{uuid.uuid4()}" for _ in range(settings.max_parallel_orders + 1)]
    async with maker() as session:
        user = await UserRepository(session).upsert_by_email(
            f"conc-{uuid.uuid4()}@example.com", "C", None, f"g-{uuid.uuid4()}"
        )
        await session.flush()
        await session.execute(
            insert(Profile).values(
                user_id=user.id, grade=Grade.JUNIOR, specialty=Specialty.WEB_DEVELOPER, stacks=["x"]
            )
        )
        entries = [
            LibraryOrder(
                slug=slug,
                specialty="web_developer",
                stacks=["x"],
                difficulty="easy",
                budget_min_cents=1,
                budget_max_cents=2,
                deadline_days=1,
                title_template="t",
                brief_template="b",
                placeholders={},
                persona="polite",
                gotchas=[],
                checklist=[],
            )
            for slug in slugs
        ]
        session.add_all(entries)
        await session.commit()
        user_id = user.id
        library_ids = [e.id for e in entries]
    try:
        yield maker, user_id, library_ids
    finally:
        async with maker() as session:
            order_ids = select(cast(Order.id, String)).where(Order.user_id == user_id)
            await session.execute(
                delete(Job).where(Job.input_data["order_id"].astext.in_(order_ids))
            )
            await session.execute(delete(Order).where(Order.user_id == user_id))
            await session.execute(delete(Profile).where(Profile.user_id == user_id))
            await session.execute(delete(User).where(User.id == user_id))
            await session.execute(delete(LibraryOrder).where(LibraryOrder.id.in_(library_ids)))
            await session.commit()


async def test_simultaneous_applies_at_cap_minus_one_allow_exactly_one(
    committed_world: tuple[async_sessionmaker[AsyncSession], uuid.UUID, list[uuid.UUID]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    maker, user_id, library_ids = committed_world
    cap = settings.max_parallel_orders
    async with maker() as session:
        for library_id in library_ids[: cap - 1]:
            await _service(session).apply(user_id, library_id, now=NOW)

    original_count = OrderRepository.count_active

    async def slow_count(self: OrderRepository, user_id: uuid.UUID) -> int:
        # holds the stale count while the other apply runs, so unlocked code reliably races
        count = await original_count(self, user_id)
        await asyncio.sleep(0.2)
        return count

    monkeypatch.setattr(OrderRepository, "count_active", slow_count)

    async def attempt(library_id: uuid.UUID) -> BaseException | None:
        async with maker() as session:
            try:
                await _service(session).apply(user_id, library_id, now=NOW)
            except ParallelOrderLimitReached as exc:
                return exc
        return None

    results = await asyncio.gather(*(attempt(library_ids[cap - 1]), attempt(library_ids[cap])))

    assert sorted(r is None for r in results) == [False, True]
    async with maker() as session:
        assert len(await OrderRepository(session).list_for_user(user_id)) == cap


async def test_simultaneous_applies_at_quota_minus_one_allow_exactly_one(
    committed_world: tuple[async_sessionmaker[AsyncSession], uuid.UUID, list[uuid.UUID]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    maker, user_id, library_ids = committed_world
    free_limit = settings.plan_limits["free"]
    monkeypatch.setattr(settings, "max_parallel_orders", 50)
    async with maker() as session:
        for library_id in library_ids[: free_limit - 1]:
            await _service(session).apply(user_id, library_id, now=NOW)

    original_count = OrderRepository.count_created_between

    async def slow_count(
        self: OrderRepository, user_id: uuid.UUID, start: datetime, end: datetime
    ) -> int:
        # holds the stale count while the other apply runs, so unlocked code reliably races
        count = await original_count(self, user_id, start, end)
        await asyncio.sleep(0.2)
        return count

    monkeypatch.setattr(OrderRepository, "count_created_between", slow_count)

    async def attempt(library_id: uuid.UUID) -> BaseException | None:
        async with maker() as session:
            try:
                await _service(session).apply(user_id, library_id, now=NOW)
            except QuotaExceeded as exc:
                return exc
        return None

    results = await asyncio.gather(
        *(attempt(library_ids[free_limit - 1]), attempt(library_ids[free_limit]))
    )

    assert sorted(r is None for r in results) == [False, True]
    async with maker() as session:
        assert len(await OrderRepository(session).list_for_user(user_id)) == free_limit
