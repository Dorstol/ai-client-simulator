from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from src.core.config import settings
from src.modules.orders.exceptions import (
    OrderAlreadyTaken,
    ParallelOrderLimitReached,
    ProfileRequired,
)
from src.modules.orders.service import OrderService
from src.modules.subscriptions.exceptions import QuotaExceeded
from src.modules.subscriptions.models import Plan
from src.modules.subscriptions.service import QuotaService

from tests.unit.orders.conftest import NOW, MakeLibraryOrder, MakeUser


async def apply_n(
    order_service: OrderService,
    make_library_order: MakeLibraryOrder,
    user_id: uuid.UUID,
    count: int,
    *,
    now: datetime,
    prefix: str = "q",
) -> None:
    for index in range(count):
        entry = await make_library_order(f"{prefix}-{now:%Y%m}-{index}")
        await order_service.apply(user_id, entry.id, now=now)


async def test_free_user_blocked_on_fourth_application_in_month(
    order_service: OrderService,
    make_library_order: MakeLibraryOrder,
    user_id: uuid.UUID,
) -> None:
    await apply_n(order_service, make_library_order, user_id, 3, now=NOW)
    fourth = await make_library_order("fourth")

    with pytest.raises(QuotaExceeded) as caught:
        await order_service.apply(user_id, fourth.id, now=NOW)

    assert (caught.value.limit, caught.value.used) == (3, 3)
    assert caught.value.code == "QUOTA_EXCEEDED"
    assert caught.value.status_code == 403
    assert fourth.id not in await order_service.taken_library_ids(user_id)
    assert len(await order_service.list_for_user(user_id)) == 3


async def test_quota_resets_next_month(
    order_service: OrderService,
    make_library_order: MakeLibraryOrder,
    user_id: uuid.UUID,
) -> None:
    await apply_n(order_service, make_library_order, user_id, 3, now=NOW)
    next_month = datetime(2026, 11, 1, 0, 0, tzinfo=UTC)
    entry = await make_library_order("november")

    order = await order_service.apply(user_id, entry.id, now=next_month)

    assert order.created_at == next_month


async def test_month_boundary_is_utc(
    order_service: OrderService,
    make_library_order: MakeLibraryOrder,
    user_id: uuid.UUID,
) -> None:
    last_instant = datetime(2026, 10, 31, 23, 59, 59, tzinfo=UTC)
    await apply_n(order_service, make_library_order, user_id, 3, now=last_instant)
    blocked = await make_library_order("still-october")

    with pytest.raises(QuotaExceeded):
        await order_service.apply(user_id, blocked.id, now=last_instant)


async def test_pro_user_has_higher_limit(
    order_service: OrderService,
    quota_service: QuotaService,
    make_library_order: MakeLibraryOrder,
    user_id: uuid.UUID,
) -> None:
    await quota_service.upgrade(user_id, Plan.PRO, now=NOW)
    await apply_n(order_service, make_library_order, user_id, 4, now=NOW)

    status = await quota_service.status(
        user_id,
        now=NOW,
        count_applications=order_service.count_applications,
    )

    assert (status.effective_plan, status.limit, status.used) == (Plan.PRO, 20, 4)


async def test_pro_user_blocked_at_pro_limit(
    quota_service: QuotaService, user_id: uuid.UUID
) -> None:
    await quota_service.upgrade(user_id, Plan.PRO, now=NOW)

    async def twenty_used(_user: uuid.UUID, _start: datetime, _end: datetime) -> int:
        return 20

    with pytest.raises(QuotaExceeded) as caught:
        await quota_service.check_can_apply(user_id, now=NOW, count_applications=twenty_used)

    assert (caught.value.limit, caught.value.used) == (20, 20)


async def test_expired_subscription_falls_back_to_free(
    order_service: OrderService,
    quota_service: QuotaService,
    make_library_order: MakeLibraryOrder,
    user_id: uuid.UUID,
) -> None:
    await quota_service.upgrade(user_id, Plan.PRO, now=NOW - timedelta(days=40))
    await apply_n(order_service, make_library_order, user_id, 3, now=NOW)
    extra = await make_library_order("extra")

    with pytest.raises(QuotaExceeded) as caught:
        await order_service.apply(user_id, extra.id, now=NOW)

    assert caught.value.limit == 3
    status = await quota_service.status(
        user_id, now=NOW, count_applications=order_service.count_applications
    )
    assert (status.plan, status.effective_plan) == (Plan.PRO, Plan.FREE)


async def test_user_without_subscription_is_free(
    quota_service: QuotaService, order_service: OrderService, user_id: uuid.UUID
) -> None:
    status = await quota_service.status(
        user_id, now=NOW, count_applications=order_service.count_applications
    )

    assert (status.plan, status.effective_plan, status.limit, status.used) == (
        Plan.FREE,
        Plan.FREE,
        settings.plan_limits["free"],
        0,
    )
    assert status.current_period_end is None


async def test_rejected_applications_do_not_consume_quota(
    order_service: OrderService,
    make_library_order: MakeLibraryOrder,
    make_user: MakeUser,
    user_id: uuid.UUID,
) -> None:
    entry = await make_library_order("taken")
    await order_service.apply(user_id, entry.id, now=NOW)
    for _ in range(5):
        with pytest.raises(OrderAlreadyTaken):
            await order_service.apply(user_id, entry.id, now=NOW)
    no_profile = await make_user("noprofile@example.com", with_profile=False)
    with pytest.raises(ProfileRequired):
        await order_service.apply(no_profile, entry.id, now=NOW)

    await apply_n(order_service, make_library_order, user_id, 2, now=NOW)

    assert len(await order_service.list_for_user(user_id)) == 3


async def test_parallel_cap_rejection_does_not_consume_quota(
    order_service: OrderService,
    make_library_order: MakeLibraryOrder,
    user_id: uuid.UUID,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "max_parallel_orders", 1)
    await apply_n(order_service, make_library_order, user_id, 1, now=NOW)
    blocked = await make_library_order("capped")
    with pytest.raises(ParallelOrderLimitReached):
        await order_service.apply(user_id, blocked.id, now=NOW)

    assert (
        await order_service.count_applications(
            user_id, datetime(2026, 10, 1, tzinfo=UTC), datetime(2026, 11, 1, tzinfo=UTC)
        )
        == 1
    )


async def test_upgrade_is_idempotent_upsert(
    quota_service: QuotaService, user_id: uuid.UUID
) -> None:
    first = await quota_service.upgrade(user_id, Plan.PRO, now=NOW)
    second = await quota_service.upgrade(user_id, Plan.PRO, now=NOW + timedelta(days=1))

    assert first.id == second.id
    assert second.current_period_end == NOW + timedelta(days=31)
