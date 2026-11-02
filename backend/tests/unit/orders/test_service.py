from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession
from src.core.config import settings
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
from src.modules.orders.models import FailReason, Order, OrderStatus
from src.modules.orders.service import OrderService

from tests.unit.orders.conftest import NOW, MakeLibraryOrder, MakeUser


async def test_apply_creates_applied_order_with_rendered_brief(
    order_service: OrderService, user_id: uuid.UUID, make_library_order: MakeLibraryOrder
) -> None:
    entry = await make_library_order()

    order = await order_service.apply(user_id, entry.id, now=NOW)

    assert order.status == OrderStatus.APPLIED
    assert order.user_id == user_id
    assert order.library_order_id == entry.id
    assert order.title.startswith("Landing for a ")
    assert "{" not in order.brief and order.brief.startswith("We are a ")
    assert " " in order.client_name
    assert order.created_at == NOW


async def test_apply_twice_for_same_library_order_raises_already_taken(
    order_service: OrderService, user_id: uuid.UUID, make_library_order: MakeLibraryOrder
) -> None:
    entry = await make_library_order()
    await order_service.apply(user_id, entry.id, now=NOW)

    with pytest.raises(OrderAlreadyTaken):
        await order_service.apply(user_id, entry.id, now=NOW)

    assert len(await order_service.list_for_user(user_id)) == 1


async def test_apply_beyond_parallel_limit_raises(
    order_service: OrderService, user_id: uuid.UUID, make_library_order: MakeLibraryOrder
) -> None:
    for i in range(settings.max_parallel_orders):
        entry = await make_library_order(f"slug-{i}")
        await order_service.apply(user_id, entry.id, now=NOW)
    extra = await make_library_order("slug-extra")

    with pytest.raises(ParallelOrderLimitReached):
        await order_service.apply(user_id, extra.id, now=NOW)

    assert len(await order_service.list_for_user(user_id)) == settings.max_parallel_orders


async def test_delivered_orders_do_not_count_toward_parallel_limit(
    order_service: OrderService,
    user_id: uuid.UUID,
    make_library_order: MakeLibraryOrder,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The fourth application of the month would otherwise hit the free-plan quota.
    monkeypatch.setattr(settings, "plan_limits", {"free": 10, "pro": 20})
    first = await order_service.apply(user_id, (await make_library_order("s0")).id, now=NOW)
    for i in range(1, settings.max_parallel_orders):
        await order_service.apply(user_id, (await make_library_order(f"s{i}")).id, now=NOW)
    for status in (OrderStatus.NEGOTIATING, OrderStatus.AGREED, OrderStatus.IN_PROGRESS):
        await order_service.transition(first.id, status)
    await order_service.transition(first.id, OrderStatus.DELIVERED)
    extra = await make_library_order("extra")

    order = await order_service.apply(user_id, extra.id, now=NOW)

    assert order.status == OrderStatus.APPLIED


async def test_apply_to_inactive_library_order_raises(
    order_service: OrderService, user_id: uuid.UUID, make_library_order: MakeLibraryOrder
) -> None:
    entry = await make_library_order(active=False)

    with pytest.raises(LibraryOrderUnavailable):
        await order_service.apply(user_id, entry.id, now=NOW)


async def test_apply_without_profile_raises(
    order_service: OrderService, make_user: MakeUser, make_library_order: MakeLibraryOrder
) -> None:
    bare = await make_user("noprofile@example.com", with_profile=False)
    entry = await make_library_order()

    with pytest.raises(ProfileRequired):
        await order_service.apply(bare, entry.id, now=NOW)


async def test_transition_rejects_illegal_jump(
    order_service: OrderService, user_id: uuid.UUID, make_library_order: MakeLibraryOrder
) -> None:
    order = await order_service.apply(user_id, (await make_library_order()).id, now=NOW)

    with pytest.raises(InvalidOrderTransition):
        await order_service.transition(order.id, OrderStatus.DELIVERED)


async def test_transition_moves_through_allowed_path(
    order_service: OrderService, user_id: uuid.UUID, make_library_order: MakeLibraryOrder
) -> None:
    order = await order_service.apply(user_id, (await make_library_order()).id, now=NOW)

    moved = await order_service.transition(order.id, OrderStatus.NEGOTIATING)

    assert moved.status == OrderStatus.NEGOTIATING


async def test_transition_from_terminal_is_rejected(
    order_service: OrderService, user_id: uuid.UUID, make_library_order: MakeLibraryOrder
) -> None:
    order = await order_service.apply(user_id, (await make_library_order()).id, now=NOW)
    await order_service.transition(order.id, OrderStatus.EXPIRED)

    with pytest.raises(InvalidOrderTransition):
        await order_service.transition(order.id, OrderStatus.NEGOTIATING)


async def test_transition_to_failed_requires_fail_reason(
    order_service: OrderService, user_id: uuid.UUID, make_library_order: MakeLibraryOrder
) -> None:
    order = await order_service.apply(user_id, (await make_library_order()).id, now=NOW)

    with pytest.raises(FailReasonRequired):
        await order_service.transition(order.id, OrderStatus.FAILED)

    failed = await order_service.transition(
        order.id, OrderStatus.FAILED, fail_reason=FailReason.LOST_TO_COMPETITOR
    )
    assert failed.status == OrderStatus.FAILED
    assert failed.fail_reason == FailReason.LOST_TO_COMPETITOR


async def test_transition_unknown_order_raises_not_found(order_service: OrderService) -> None:
    with pytest.raises(OrderNotFound):
        await order_service.transition(uuid.uuid4(), OrderStatus.NEGOTIATING)


async def test_get_foreign_order_raises_not_found(
    order_service: OrderService,
    user_id: uuid.UUID,
    make_user: MakeUser,
    make_library_order: MakeLibraryOrder,
) -> None:
    order = await order_service.apply(user_id, (await make_library_order()).id, now=NOW)
    stranger = await make_user("stranger@example.com")

    assert (await order_service.get(order.id, user_id)).id == order.id
    with pytest.raises(OrderNotFound):
        await order_service.get(order.id, stranger)
    with pytest.raises(OrderNotFound):
        await order_service.get(uuid.uuid4(), user_id)


async def test_taken_library_ids(
    order_service: OrderService,
    user_id: uuid.UUID,
    make_user: MakeUser,
    make_library_order: MakeLibraryOrder,
) -> None:
    a = await make_library_order("a")
    b = await make_library_order("b")
    await order_service.apply(user_id, a.id, now=NOW)
    other = await make_user("o@example.com")
    await order_service.apply(other, b.id, now=NOW)

    assert await order_service.taken_library_ids(user_id) == {a.id}


async def test_count_applications_half_open_interval(
    order_service: OrderService,
    user_id: uuid.UUID,
    make_user: MakeUser,
    make_library_order: MakeLibraryOrder,
) -> None:
    start = datetime(2026, 10, 1, tzinfo=UTC)
    end = datetime(2026, 11, 1, tzinfo=UTC)
    for slug, when in [
        ("before", datetime(2026, 9, 30, 23, 59, 59, tzinfo=UTC)),
        ("at-start", start),
        ("inside", datetime(2026, 10, 15, tzinfo=UTC)),
        ("at-end", end),
    ]:
        await order_service.apply(user_id, (await make_library_order(slug)).id, now=when)
        # keep the parallel limit out of the way
        for order in await order_service.list_for_user(user_id):
            if order.status == OrderStatus.APPLIED:
                await order_service.transition(order.id, OrderStatus.EXPIRED)
    other = await make_user("o@example.com")
    await order_service.apply(other, (await make_library_order("o")).id, now=start)

    assert await order_service.count_applications(user_id, start, end) == 2


async def test_record_terms_moves_negotiating_to_agreed(
    order_service: OrderService, user_id: uuid.UUID, make_library_order: MakeLibraryOrder
) -> None:
    order = await order_service.apply(user_id, (await make_library_order()).id, now=NOW)
    await order_service.transition(order.id, OrderStatus.NEGOTIATING)

    agreed = await order_service.record_terms(
        order.id, user_id, price_cents=9000, deadline_days=4, scope="One page"
    )

    assert agreed.status == OrderStatus.AGREED
    assert (agreed.agreed_price_cents, agreed.agreed_deadline_days, agreed.agreed_scope) == (
        9000,
        4,
        "One page",
    )


async def test_record_terms_again_while_agreed_keeps_agreed(
    order_service: OrderService, user_id: uuid.UUID, make_library_order: MakeLibraryOrder
) -> None:
    order = await order_service.apply(user_id, (await make_library_order()).id, now=NOW)
    await order_service.transition(order.id, OrderStatus.NEGOTIATING)
    await order_service.record_terms(
        order.id, user_id, price_cents=9000, deadline_days=4, scope="One page"
    )

    again = await order_service.record_terms(
        order.id, user_id, price_cents=8000, deadline_days=5, scope="Two pages"
    )

    assert again.status == OrderStatus.AGREED
    assert again.agreed_price_cents == 8000 and again.agreed_scope == "Two pages"


async def test_record_terms_rejected_from_wrong_status(
    order_service: OrderService, user_id: uuid.UUID, make_library_order: MakeLibraryOrder
) -> None:
    order = await order_service.apply(user_id, (await make_library_order()).id, now=NOW)

    with pytest.raises(InvalidOrderTransition):
        await order_service.record_terms(
            order.id, user_id, price_cents=1, deadline_days=1, scope="x"
        )


async def test_record_terms_foreign_order_not_found(
    order_service: OrderService,
    user_id: uuid.UUID,
    make_user: MakeUser,
    make_library_order: MakeLibraryOrder,
) -> None:
    order = await order_service.apply(user_id, (await make_library_order()).id, now=NOW)
    stranger = await make_user("s@example.com")

    with pytest.raises(OrderNotFound):
        await order_service.record_terms(
            order.id, stranger, price_cents=1, deadline_days=1, scope="x"
        )


async def _expire_behind_the_back(
    order_service: OrderService,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    target: OrderStatus,
) -> None:
    repository = order_service.repository
    original_get, original_get_for_user = repository.get, repository.get_for_user

    async def change_behind_the_back(order_id: uuid.UUID) -> None:
        await db_session.execute(
            update(Order)
            .where(Order.id == order_id)
            .values(status=target, fail_reason=None)
            .execution_options(synchronize_session=False)
        )

    async def stale_get(order_id: uuid.UUID) -> Order | None:
        order = await original_get(order_id)
        await change_behind_the_back(order_id)
        return order

    async def stale_get_for_user(order_id: uuid.UUID, user_id: uuid.UUID) -> Order | None:
        order = await original_get_for_user(order_id, user_id)
        await change_behind_the_back(order_id)
        return order

    monkeypatch.setattr(repository, "get", stale_get)
    monkeypatch.setattr(repository, "get_for_user", stale_get_for_user)


async def test_transition_does_not_resurrect_order_expired_concurrently(
    order_service: OrderService,
    db_session: AsyncSession,
    user_id: uuid.UUID,
    make_library_order: MakeLibraryOrder,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    order = await order_service.apply(user_id, (await make_library_order()).id, now=NOW)
    await _expire_behind_the_back(order_service, db_session, monkeypatch, OrderStatus.EXPIRED)

    with pytest.raises(InvalidOrderTransition):
        await order_service.transition(order.id, OrderStatus.NEGOTIATING)

    monkeypatch.undo()
    assert (await order_service.get(order.id, user_id)).status == OrderStatus.EXPIRED


async def test_transition_does_not_overwrite_failed_with_delivered(
    order_service: OrderService,
    db_session: AsyncSession,
    user_id: uuid.UUID,
    make_library_order: MakeLibraryOrder,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    order = await order_service.apply(user_id, (await make_library_order()).id, now=NOW)
    for status in (OrderStatus.NEGOTIATING, OrderStatus.AGREED, OrderStatus.IN_PROGRESS):
        await order_service.transition(order.id, status)
    await _expire_behind_the_back(order_service, db_session, monkeypatch, OrderStatus.FAILED)

    with pytest.raises(InvalidOrderTransition):
        await order_service.transition(order.id, OrderStatus.DELIVERED)

    monkeypatch.undo()
    assert (await order_service.get(order.id, user_id)).status == OrderStatus.FAILED


async def test_record_terms_does_not_overwrite_concurrently_expired_order(
    order_service: OrderService,
    db_session: AsyncSession,
    user_id: uuid.UUID,
    make_library_order: MakeLibraryOrder,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    order = await order_service.apply(user_id, (await make_library_order()).id, now=NOW)
    await order_service.transition(order.id, OrderStatus.NEGOTIATING)
    await _expire_behind_the_back(order_service, db_session, monkeypatch, OrderStatus.EXPIRED)

    with pytest.raises(InvalidOrderTransition):
        await order_service.record_terms(
            order.id, user_id, price_cents=1, deadline_days=1, scope="x"
        )

    monkeypatch.undo()
    fresh = await order_service.get(order.id, user_id)
    assert fresh.status == OrderStatus.EXPIRED and fresh.agreed_price_cents is None


async def test_apply_renders_with_order_seed(
    order_service: OrderService, user_id: uuid.UUID, make_library_order: MakeLibraryOrder
) -> None:
    entry = await make_library_order()

    order = await order_service.apply(user_id, entry.id, now=NOW)

    seed = order_seed(user_id, entry.id)
    assert order.title == BriefRenderer().render(entry.title_template, entry.placeholders, seed)


async def _in_progress_order(
    order_service: OrderService, user_id: uuid.UUID, make_library_order: MakeLibraryOrder
) -> Order:
    order = await order_service.apply(user_id, (await make_library_order()).id, now=NOW)
    for status in (OrderStatus.NEGOTIATING, OrderStatus.AGREED, OrderStatus.IN_PROGRESS):
        order = await order_service.transition(order.id, status)
    return order


async def test_mark_delivered_records_delivery(
    order_service: OrderService, user_id: uuid.UUID, make_library_order: MakeLibraryOrder
) -> None:
    order = await _in_progress_order(order_service, user_id, make_library_order)

    delivered = await order_service.mark_delivered(
        order.id,
        user_id,
        url="https://site.example/",
        repo_url="https://github.com/ada/site",
        declared_stack=["vue"],
        now=NOW,
    )

    assert delivered.status == OrderStatus.DELIVERED
    fresh = await order_service.get(order.id, user_id)
    assert fresh.delivered_url == "https://site.example/"
    assert fresh.repo_url == "https://github.com/ada/site"
    assert fresh.declared_stack == ["vue"]
    assert fresh.delivered_at == NOW


@pytest.mark.parametrize("status", [OrderStatus.EXPIRED, OrderStatus.DELIVERED, OrderStatus.AGREED])
async def test_mark_delivered_only_moves_an_in_progress_order(
    order_service: OrderService,
    db_session: AsyncSession,
    user_id: uuid.UUID,
    make_library_order: MakeLibraryOrder,
    status: OrderStatus,
) -> None:
    order = await _in_progress_order(order_service, user_id, make_library_order)
    await db_session.execute(
        update(Order)
        .where(Order.id == order.id)
        .values(status=status)
        .execution_options(synchronize_session=False)
    )

    with pytest.raises(InvalidOrderTransition):
        await order_service.mark_delivered(
            order.id,
            user_id,
            url="https://x.example/",
            repo_url=None,
            declared_stack=["vue"],
            now=NOW,
        )

    fresh = await order_service.get(order.id, user_id)
    assert fresh.status == status
    assert fresh.delivered_url is None


async def test_mark_delivered_foreign_order_not_found(
    order_service: OrderService,
    user_id: uuid.UUID,
    make_user: MakeUser,
    make_library_order: MakeLibraryOrder,
) -> None:
    order = await _in_progress_order(order_service, user_id, make_library_order)
    stranger = await make_user("s@example.com")

    with pytest.raises(OrderNotFound):
        await order_service.mark_delivered(
            order.id,
            stranger,
            url="https://x.example/",
            repo_url=None,
            declared_stack=["vue"],
            now=NOW,
        )

    assert (await order_service.get(order.id, user_id)).status == OrderStatus.IN_PROGRESS
