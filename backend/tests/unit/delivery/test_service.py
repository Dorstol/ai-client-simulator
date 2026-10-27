from __future__ import annotations

import uuid
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from src.core.config import settings
from src.core.jobs.models import Job
from src.modules.delivery.exceptions import (
    DeclaredStackInvalid,
    DeliveryNotAllowed,
    DeliveryWindowClosed,
    InvalidRepoUrl,
    UnsafeUrl,
)
from src.modules.delivery.service import REVIEW_DELIVERY_JOB, DeliveryService
from src.modules.lifecycle.processors import OrderExpireProcessor
from src.modules.orders.exceptions import OrderNotFound
from src.modules.orders.models import Order, OrderStatus
from src.modules.orders.repository import OrderRepository
from src.modules.orders.service import ORDER_EXPIRE_JOB, OrderService

from tests.unit.delivery.conftest import NOW, SITE_URL, MakeOrder, MakeUser

GRACE = timedelta(hours=settings.late_grace_hours)
DEADLINE = NOW + timedelta(days=4)
GITHUB_REPO = "https://github.com/ada/bakery-landing"


async def jobs_of(db_session: AsyncSession, job_type: str) -> list[Job]:
    return list((await db_session.scalars(select(Job).where(Job.type == job_type))).all())


async def assert_untouched(
    db_session: AsyncSession, order_service: OrderService, order: Order, status: OrderStatus
) -> None:
    fresh = await order_service.get_by_id(order.id)
    assert fresh.status == status
    assert fresh.delivered_url is None
    assert fresh.repo_url is None
    assert fresh.declared_stack is None
    assert fresh.delivered_at is None
    assert await jobs_of(db_session, REVIEW_DELIVERY_JOB) == []


def stale_copy(order: Order, status: OrderStatus) -> Order:
    # Transient copy: mutating the attached order would be flushed back to the database.
    return Order(
        id=order.id,
        user_id=order.user_id,
        library_order_id=order.library_order_id,
        status=status,
        client_name=order.client_name,
        title=order.title,
        brief=order.brief,
        deadline_at=order.deadline_at,
        created_at=order.created_at,
    )


async def test_submit_marks_order_delivered_and_enqueues_review(
    db_session: AsyncSession,
    delivery_service: DeliveryService,
    order_service: OrderService,
    make_order: MakeOrder,
) -> None:
    order = await make_order()
    when = NOW + timedelta(days=1)

    delivered = await delivery_service.submit(
        order.id, order.user_id, SITE_URL, "Vue, NUXT ,vue", GITHUB_REPO, now=when
    )

    assert delivered.status == OrderStatus.DELIVERED
    fresh = await order_service.get_by_id(order.id)
    assert fresh.status == OrderStatus.DELIVERED
    assert fresh.delivered_url == SITE_URL
    assert fresh.repo_url == GITHUB_REPO
    assert fresh.declared_stack == ["vue", "nuxt"]
    assert fresh.delivered_at == when
    [job] = await jobs_of(db_session, REVIEW_DELIVERY_JOB)
    assert job.input_data == {"order_id": str(order.id)}
    assert job.dedupe_key == f"review:{order.id}"
    assert job.run_at == when


def test_review_job_type_is_review_delivery() -> None:
    assert REVIEW_DELIVERY_JOB == "review_delivery"


@pytest.mark.parametrize(
    "status",
    [
        OrderStatus.APPLIED,
        OrderStatus.NEGOTIATING,
        OrderStatus.AGREED,
        OrderStatus.DELIVERED,
        OrderStatus.EXPIRED,
    ],
)
async def test_submit_requires_in_progress_order(
    db_session: AsyncSession,
    delivery_service: DeliveryService,
    order_service: OrderService,
    make_order: MakeOrder,
    status: OrderStatus,
) -> None:
    order = await make_order(status)

    with pytest.raises(DeliveryNotAllowed):
        await delivery_service.submit(order.id, order.user_id, SITE_URL, "vue", None, now=NOW)

    await assert_untouched(db_session, order_service, order, status)


async def test_submit_after_grace_is_rejected(
    db_session: AsyncSession,
    delivery_service: DeliveryService,
    order_service: OrderService,
    make_order: MakeOrder,
) -> None:
    order = await make_order()

    with pytest.raises(DeliveryWindowClosed):
        await delivery_service.submit(
            order.id, order.user_id, SITE_URL, "vue", None, now=DEADLINE + GRACE + timedelta(days=3)
        )

    await assert_untouched(db_session, order_service, order, OrderStatus.IN_PROGRESS)


@pytest.mark.parametrize(
    ("when", "accepted"),
    [
        (DEADLINE, True),
        (DEADLINE + timedelta(seconds=1), True),
        (DEADLINE + timedelta(hours=1), True),
        (DEADLINE + GRACE, True),
        (DEADLINE + GRACE + timedelta(seconds=1), False),
    ],
)
async def test_submit_window_ends_exactly_at_deadline_plus_grace(
    db_session: AsyncSession,
    delivery_service: DeliveryService,
    order_service: OrderService,
    make_order: MakeOrder,
    when: datetime,
    accepted: bool,
) -> None:
    order = await make_order()
    assert order.deadline_at == DEADLINE

    if accepted:
        await delivery_service.submit(order.id, order.user_id, SITE_URL, "vue", None, now=when)
        assert (await order_service.get_by_id(order.id)).status == OrderStatus.DELIVERED
    else:
        with pytest.raises(DeliveryWindowClosed):
            await delivery_service.submit(order.id, order.user_id, SITE_URL, "vue", None, now=when)
        await assert_untouched(db_session, order_service, order, OrderStatus.IN_PROGRESS)


async def test_submit_twice_does_not_enqueue_second_review(
    db_session: AsyncSession,
    delivery_service: DeliveryService,
    order_service: OrderService,
    make_order: MakeOrder,
) -> None:
    order = await make_order()
    await delivery_service.submit(order.id, order.user_id, SITE_URL, "vue", None, now=NOW)

    with pytest.raises(DeliveryNotAllowed):
        await delivery_service.submit(
            order.id,
            order.user_id,
            "https://other.example/",
            "react",
            None,
            now=NOW + timedelta(hours=1),
        )

    assert len(await jobs_of(db_session, REVIEW_DELIVERY_JOB)) == 1
    fresh = await order_service.get_by_id(order.id)
    assert fresh.delivered_url == SITE_URL
    assert fresh.declared_stack == ["vue"]


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/",
        "http://localhost:3000/",
        "http://169.254.169.254/latest/meta-data",
        "http://10.0.0.5/",
        "http://[::1]/",
        "http://internal.example/",
        "http://mixed.example/",
        "file:///etc/passwd",
        "http://user:pw@site.example/",
        "ftp://site.example/",
        "",
    ],
)
async def test_unsafe_url_is_rejected_before_any_state_change(
    db_session: AsyncSession,
    delivery_service: DeliveryService,
    order_service: OrderService,
    make_order: MakeOrder,
    url: str,
) -> None:
    order = await make_order()

    with pytest.raises(UnsafeUrl):
        await delivery_service.submit(order.id, order.user_id, url, "vue", GITHUB_REPO, now=NOW)

    await assert_untouched(db_session, order_service, order, OrderStatus.IN_PROGRESS)


async def test_url_surrounding_whitespace_is_ignored(
    delivery_service: DeliveryService, make_order: MakeOrder
) -> None:
    order = await make_order()

    delivered = await delivery_service.submit(
        order.id, order.user_id, f"  {SITE_URL}\n", "vue", None, now=NOW
    )

    assert delivered.delivered_url == SITE_URL


@pytest.mark.parametrize(
    "repo_url",
    [
        "http://github.com/ada/bakery",
        "https://gitlab.com/ada/bakery",
        "https://github.com/ada",
        "https://github.com/ada/bakery/tree/main",
        "https://github.com/ada/bakery?tab=readme",
        "https://github.com/ada/bakery#readme",
        "https://user@github.com/ada/bakery",
        "https://github.com.evil.example/ada/bakery",
        "https://github.com/-ada/bakery",
        "https://github.com/ada/..",
        "https://github.com/ada/.git",
        "git@github.com:ada/bakery.git",
    ],
)
async def test_invalid_repo_url_is_rejected(
    db_session: AsyncSession,
    delivery_service: DeliveryService,
    order_service: OrderService,
    make_order: MakeOrder,
    repo_url: str,
) -> None:
    order = await make_order()

    with pytest.raises(InvalidRepoUrl):
        await delivery_service.submit(order.id, order.user_id, SITE_URL, "vue", repo_url, now=NOW)

    await assert_untouched(db_session, order_service, order, OrderStatus.IN_PROGRESS)


@pytest.mark.parametrize(
    ("repo_url", "stored"),
    [
        ("https://github.com/ada/bakery-landing", GITHUB_REPO),
        ("https://github.com/ada/bakery-landing/", GITHUB_REPO),
        ("https://github.com/ada/bakery-landing.git", GITHUB_REPO),
        ("  https://github.com/Ada-Lovelace/site.v2  ", "https://github.com/Ada-Lovelace/site.v2"),
        ("   ", None),
        (None, None),
    ],
)
async def test_repo_url_is_canonicalized(
    delivery_service: DeliveryService,
    make_order: MakeOrder,
    repo_url: str | None,
    stored: str | None,
) -> None:
    order = await make_order()

    delivered = await delivery_service.submit(
        order.id, order.user_id, SITE_URL, "vue", repo_url, now=NOW
    )

    assert delivered.repo_url == stored


@pytest.mark.parametrize(
    "declared_stack",
    ["", "   ", " , ,", ",".join(f"tech{n}" for n in range(11)), "x" * 51],
)
async def test_invalid_declared_stack_is_rejected(
    db_session: AsyncSession,
    delivery_service: DeliveryService,
    order_service: OrderService,
    make_order: MakeOrder,
    declared_stack: str,
) -> None:
    order = await make_order()

    with pytest.raises(DeclaredStackInvalid):
        await delivery_service.submit(
            order.id, order.user_id, SITE_URL, declared_stack, None, now=NOW
        )

    await assert_untouched(db_session, order_service, order, OrderStatus.IN_PROGRESS)


async def test_submit_foreign_order_is_not_found(
    db_session: AsyncSession,
    delivery_service: DeliveryService,
    order_service: OrderService,
    make_order: MakeOrder,
    make_user: MakeUser,
) -> None:
    order = await make_order()
    stranger = await make_user("mallory@example.com")

    with pytest.raises(OrderNotFound):
        await delivery_service.submit(order.id, stranger, SITE_URL, "vue", None, now=NOW)

    await assert_untouched(db_session, order_service, order, OrderStatus.IN_PROGRESS)


async def test_submit_unknown_order_is_not_found(
    delivery_service: DeliveryService, user_id: uuid.UUID
) -> None:
    with pytest.raises(OrderNotFound):
        await delivery_service.submit(uuid.uuid4(), user_id, SITE_URL, "vue", None, now=NOW)


async def test_submit_loses_to_expiry_that_lands_after_the_status_read(
    db_session: AsyncSession,
    delivery_service: DeliveryService,
    order_service: OrderService,
    make_order: MakeOrder,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    order = await make_order()
    repository = order_service.repository
    original = repository.get_for_user

    async def stale_get_for_user(order_id: uuid.UUID, user_id: uuid.UUID) -> Order | None:
        # The service sees in_progress, then order_expire commits before the CAS runs.
        loaded = await original(order_id, user_id)
        await db_session.execute(
            update(Order)
            .where(Order.id == order_id)
            .values(status=OrderStatus.EXPIRED)
            .execution_options(synchronize_session=False)
        )
        return loaded

    monkeypatch.setattr(repository, "get_for_user", stale_get_for_user)

    with pytest.raises(DeliveryNotAllowed):
        await delivery_service.submit(
            order.id, order.user_id, SITE_URL, "vue", None, now=DEADLINE + GRACE
        )

    monkeypatch.undo()
    await assert_untouched(db_session, order_service, order, OrderStatus.EXPIRED)


async def test_expiry_that_read_a_stale_in_progress_copy_keeps_the_delivery(
    db_session: AsyncSession,
    delivery_service: DeliveryService,
    order_service: OrderService,
    make_order: MakeOrder,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    order = await make_order()
    await delivery_service.submit(
        order.id, order.user_id, SITE_URL, "vue", None, now=DEADLINE + GRACE
    )
    original = OrderRepository.get

    async def stale_get(self: OrderRepository, order_id: uuid.UUID) -> Order | None:
        # order_expire's reads still see in_progress although the delivery already committed.
        loaded = await original(self, order_id)
        assert loaded is not None
        return stale_copy(loaded, OrderStatus.IN_PROGRESS)

    monkeypatch.setattr(OrderRepository, "get", stale_get)
    [expire_job] = await jobs_of(db_session, ORDER_EXPIRE_JOB)

    await OrderExpireProcessor(db_session).process(expire_job)

    monkeypatch.undo()
    fresh = await order_service.get_by_id(order.id)
    assert fresh.status == OrderStatus.DELIVERED
    assert fresh.delivered_url == SITE_URL


async def test_expiry_at_the_boundary_after_submit_keeps_the_delivery(
    db_session: AsyncSession,
    delivery_service: DeliveryService,
    order_service: OrderService,
    make_order: MakeOrder,
) -> None:
    order = await make_order()
    [expire_job] = await jobs_of(db_session, ORDER_EXPIRE_JOB)
    assert expire_job.run_at == DEADLINE + GRACE

    await delivery_service.submit(
        order.id, order.user_id, SITE_URL, "vue", None, now=DEADLINE + GRACE
    )
    await OrderExpireProcessor(db_session).process(expire_job)

    assert (await order_service.get_by_id(order.id)).status == OrderStatus.DELIVERED
    assert len(await jobs_of(db_session, REVIEW_DELIVERY_JOB)) == 1


async def test_submit_at_the_boundary_after_expiry_is_rejected(
    db_session: AsyncSession,
    delivery_service: DeliveryService,
    order_service: OrderService,
    make_order: MakeOrder,
) -> None:
    order = await make_order()
    [expire_job] = await jobs_of(db_session, ORDER_EXPIRE_JOB)
    await OrderExpireProcessor(db_session).process(expire_job)

    with pytest.raises(DeliveryNotAllowed):
        await delivery_service.submit(
            order.id, order.user_id, SITE_URL, "vue", None, now=DEADLINE + GRACE
        )

    await assert_untouched(db_session, order_service, order, OrderStatus.EXPIRED)
