from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from freezegun import freeze_time
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from src.core.config import settings
from src.core.jobs.models import Job, JobStatus
from src.core.jobs.processors import PROCESSOR_MAP
from src.modules.chat.models import MessageRole
from src.modules.chat.service import ChatService
from src.modules.library.models import Persona
from src.modules.lifecycle.processors import (
    ClientCheckInProcessor,
    ClientPatienceProcessor,
    OrderExpireProcessor,
    RequirementsChangeProcessor,
)
from src.modules.lifecycle.service import LifecycleService
from src.modules.lifecycle.templates import CHECK_IN, LOST_TO_COMPETITOR
from src.modules.orders.exceptions import InvalidOrderTransition
from src.modules.orders.models import FailReason, Order, OrderStatus
from src.modules.orders.service import OrderService
from src.modules.users.models import User

from tests.unit.lifecycle.conftest import NOW, MakeOrder, RunWorker

PATIENCE = timedelta(hours=settings.client_patience_hours)
GRACE = timedelta(hours=settings.late_grace_hours)


async def jobs_of(db_session: AsyncSession, job_type: str) -> list[Job]:
    statement = select(Job).where(Job.type == job_type).order_by(Job.run_at)
    return list((await db_session.scalars(statement)).all())


async def set_locale(db_session: AsyncSession, user_id: uuid.UUID, locale: str) -> None:
    user = await db_session.get(User, user_id)
    assert user is not None
    user.locale = locale
    await db_session.flush()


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


def test_lifecycle_processors_are_registered() -> None:
    assert PROCESSOR_MAP["client_patience"] is ClientPatienceProcessor
    assert PROCESSOR_MAP["client_check_in"] is ClientCheckInProcessor
    assert PROCESSOR_MAP["requirements_change"] is RequirementsChangeProcessor
    assert PROCESSOR_MAP["order_expire"] is OrderExpireProcessor


def test_worker_module_imports_lifecycle_processors() -> None:
    import src.worker  # noqa: F401  # pyright: ignore[reportUnusedImport]

    assert PROCESSOR_MAP["order_expire"] is OrderExpireProcessor


@pytest.mark.parametrize("status", [OrderStatus.APPLIED, OrderStatus.NEGOTIATING])
async def test_patience_expiry_fails_order_with_lost_to_competitor(
    db_session: AsyncSession,
    chat_service: ChatService,
    order_service: OrderService,
    make_order: MakeOrder,
    run_worker: RunWorker,
    status: OrderStatus,
) -> None:
    order = await make_order(status)

    with freeze_time(NOW + PATIENCE):
        await run_worker(NOW + PATIENCE)

    failed = await order_service.get_by_id(order.id)
    assert failed.status == OrderStatus.FAILED
    assert failed.fail_reason == FailReason.LOST_TO_COMPETITOR
    [message] = await chat_service.transcript(order.id)
    assert message.role == MessageRole.SYSTEM
    assert message.content == LOST_TO_COMPETITOR["en"]
    assert message.idempotency_key == "lost_to_competitor"
    [job] = await jobs_of(db_session, "client_patience")
    assert job.status == JobStatus.COMPLETED


async def test_patience_reenqueues_when_user_wrote_recently(
    db_session: AsyncSession,
    chat_service: ChatService,
    order_service: OrderService,
    make_order: MakeOrder,
    run_worker: RunWorker,
) -> None:
    order = await make_order(OrderStatus.NEGOTIATING)
    wrote_at = NOW + timedelta(hours=10)
    await chat_service.send_user_message(order.id, order.user_id, "Hello", now=wrote_at)

    with freeze_time(NOW + PATIENCE):
        await run_worker(NOW + PATIENCE)

    assert (await order_service.get_by_id(order.id)).status == OrderStatus.NEGOTIATING
    first, second = await jobs_of(db_session, "client_patience")
    assert first.status == JobStatus.COMPLETED
    assert second.status == JobStatus.QUEUED
    assert second.run_at == wrote_at + PATIENCE
    assert second.dedupe_key == f"patience:{order.id}:{(wrote_at + PATIENCE).isoformat()}"
    assert second.input_data == {"order_id": str(order.id)}


async def test_patience_waits_while_the_client_owes_a_reply(
    db_session: AsyncSession,
    chat_service: ChatService,
    order_service: OrderService,
    make_order: MakeOrder,
    run_worker: RunWorker,
    caplog: pytest.LogCaptureFixture,
) -> None:
    order = await make_order(OrderStatus.NEGOTIATING)
    # The client reply job never produces a reply (run_worker stubs it out).
    await chat_service.send_user_message(order.id, order.user_id, "Price?", now=NOW)

    with freeze_time(NOW + PATIENCE), caplog.at_level("WARNING"):
        await run_worker(NOW + PATIENCE)

    assert (await order_service.get_by_id(order.id)).status == OrderStatus.NEGOTIATING
    first, second = await jobs_of(db_session, "client_patience")
    assert first.status == JobStatus.COMPLETED
    assert second.status == JobStatus.QUEUED
    assert second.run_at == NOW + 2 * PATIENCE
    assert str(order.id) in caplog.text
    assert [m.role for m in await chat_service.transcript(order.id)] == [MessageRole.USER]


async def test_patience_counts_from_the_clients_reply(
    chat_service: ChatService,
    order_service: OrderService,
    lifecycle_service: LifecycleService,
    make_order: MakeOrder,
) -> None:
    order = await make_order(OrderStatus.NEGOTIATING)
    await chat_service.send_user_message(order.id, order.user_id, "Price?", now=NOW)
    reply = await chat_service.post_client_message(
        order.id, "Around $150.", now=NOW + timedelta(minutes=1), delay_seconds=3600
    )

    assert await lifecycle_service.check_patience(order.id, NOW + PATIENCE) == (
        reply.deliver_at + PATIENCE
    )
    assert (await order_service.get_by_id(order.id)).status == OrderStatus.NEGOTIATING

    assert await lifecycle_service.check_patience(order.id, reply.deliver_at + PATIENCE) is None
    failed = await order_service.get_by_id(order.id)
    assert (failed.status, failed.fail_reason) == (
        OrderStatus.FAILED,
        FailReason.LOST_TO_COMPETITOR,
    )


async def test_patience_is_noop_for_in_progress_order(
    db_session: AsyncSession,
    order_service: OrderService,
    make_order: MakeOrder,
    run_worker: RunWorker,
) -> None:
    order = await make_order(OrderStatus.IN_PROGRESS)

    with freeze_time(NOW + PATIENCE):
        await run_worker(NOW + PATIENCE)

    assert (await order_service.get_by_id(order.id)).status == OrderStatus.IN_PROGRESS
    [job] = await jobs_of(db_session, "client_patience")
    assert job.status == JobStatus.COMPLETED
    assert len(await jobs_of(db_session, "client_patience")) == 1


async def test_patience_replay_after_failure_still_posts_system_message(
    chat_service: ChatService,
    order_service: OrderService,
    lifecycle_service: LifecycleService,
    make_order: MakeOrder,
) -> None:
    order = await make_order(OrderStatus.NEGOTIATING)
    await order_service.transition(
        order.id, OrderStatus.FAILED, fail_reason=FailReason.LOST_TO_COMPETITOR
    )

    await lifecycle_service.check_patience(order.id, NOW + PATIENCE)
    await lifecycle_service.check_patience(order.id, NOW + PATIENCE)

    assert [m.role for m in await chat_service.transcript(order.id)] == [MessageRole.SYSTEM]


async def test_patience_ignores_stale_status_race(
    chat_service: ChatService,
    order_service: OrderService,
    lifecycle_service: LifecycleService,
    make_order: MakeOrder,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    order = await make_order(OrderStatus.NEGOTIATING)

    async def lost_race(*_: object, **__: object) -> Order:
        raise InvalidOrderTransition("in_progress", "failed")

    monkeypatch.setattr(order_service, "transition", lost_race)

    assert await lifecycle_service.check_patience(order.id, NOW + PATIENCE) is None

    assert await chat_service.transcript(order.id) == []


async def test_expire_ignores_stale_status_race(
    order_service: OrderService,
    lifecycle_service: LifecycleService,
    make_order: MakeOrder,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    order = await make_order(OrderStatus.IN_PROGRESS)

    async def lost_race(*_: object, **__: object) -> Order:
        raise InvalidOrderTransition("delivered", "expired")

    monkeypatch.setattr(order_service, "transition", lost_race)

    await lifecycle_service.expire_if_overdue(order.id)

    assert (await order_service.get_by_id(order.id)).status == OrderStatus.IN_PROGRESS


@pytest.mark.parametrize("moved_to", [OrderStatus.IN_PROGRESS, OrderStatus.DELIVERED])
async def test_patience_does_not_fail_order_that_progressed_after_the_read(
    chat_service: ChatService,
    order_service: OrderService,
    lifecycle_service: LifecycleService,
    make_order: MakeOrder,
    user_id: uuid.UUID,
    monkeypatch: pytest.MonkeyPatch,
    moved_to: OrderStatus,
) -> None:
    order = await make_order(OrderStatus.AGREED)
    original = order_service.get_by_id

    async def read_then_progress(order_id: uuid.UUID) -> Order:
        loaded = await original(order_id)
        seen = loaded.status
        monkeypatch.setattr(order_service, "get_by_id", original)
        await order_service.confirm_agreement(order_id, user_id, now=NOW)
        if moved_to == OrderStatus.DELIVERED:
            await order_service.transition(order_id, OrderStatus.DELIVERED)
        return stale_copy(loaded, seen)

    monkeypatch.setattr(order_service, "get_by_id", read_then_progress)

    assert await lifecycle_service.check_patience(order.id, NOW + PATIENCE) is None

    final = await original(order.id)
    assert final.status == moved_to
    assert final.fail_reason is None
    assert await chat_service.transcript(order.id) == []


async def test_expire_does_not_flip_order_delivered_after_the_read(
    order_service: OrderService,
    lifecycle_service: LifecycleService,
    make_order: MakeOrder,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    order = await make_order(OrderStatus.IN_PROGRESS)
    repository = order_service.repository
    original = repository.get

    async def stale_get(order_id: uuid.UUID) -> Order | None:
        # Both the processor's read and the one inside transition() see a stale in_progress copy
        # while the row is delivered, so only the CAS guard can stop the write.
        loaded = await original(order_id)
        assert loaded is not None
        stale = stale_copy(loaded, OrderStatus.IN_PROGRESS)
        monkeypatch.setattr(repository, "get", original)
        await order_service.transition(order_id, OrderStatus.DELIVERED)

        async def second_read(_: uuid.UUID) -> Order | None:
            monkeypatch.setattr(repository, "get", original)
            return stale

        monkeypatch.setattr(repository, "get", second_read)
        return stale

    monkeypatch.setattr(repository, "get", stale_get)

    await lifecycle_service.expire_if_overdue(order.id)

    final = await original(order.id)
    assert final is not None
    assert final.status == OrderStatus.DELIVERED


async def test_check_in_is_localized_and_mentions_deadline(
    db_session: AsyncSession,
    chat_service: ChatService,
    make_order: MakeOrder,
    run_worker: RunWorker,
    user_id: uuid.UUID,
) -> None:
    await set_locale(db_session, user_id, "ru")
    order = await make_order(OrderStatus.IN_PROGRESS)
    check_in_time = NOW + timedelta(days=2)

    with freeze_time(check_in_time):
        await run_worker(check_in_time)

    [message] = await chat_service.transcript(order.id)
    assert message.role == MessageRole.CLIENT
    assert message.content == CHECK_IN["ru"].format(deadline="2026-10-30")
    assert message.idempotency_key == "check_in"


async def test_check_in_falls_back_to_english_for_unknown_locale(
    db_session: AsyncSession,
    chat_service: ChatService,
    make_order: MakeOrder,
    run_worker: RunWorker,
    user_id: uuid.UUID,
) -> None:
    await set_locale(db_session, user_id, "xx")
    order = await make_order(OrderStatus.IN_PROGRESS)

    with freeze_time(NOW + timedelta(days=2)):
        await run_worker(NOW + timedelta(days=2))

    [message] = await chat_service.transcript(order.id)
    assert message.content == CHECK_IN["en"].format(deadline="2026-10-30")


async def test_check_in_posts_once_even_when_job_runs_twice(
    db_session: AsyncSession, chat_service: ChatService, make_order: MakeOrder
) -> None:
    order = await make_order(OrderStatus.IN_PROGRESS)
    [job] = await jobs_of(db_session, "client_check_in")

    with freeze_time(NOW + timedelta(days=2)):
        await ClientCheckInProcessor(db_session).process(job)
        await ClientCheckInProcessor(db_session).process(job)

    assert len(await chat_service.transcript(order.id)) == 1


async def test_check_in_skipped_when_order_not_in_progress(
    db_session: AsyncSession, chat_service: ChatService, make_order: MakeOrder
) -> None:
    order = await make_order(OrderStatus.DELIVERED)
    [job] = await jobs_of(db_session, "client_check_in")

    with freeze_time(NOW + timedelta(days=2)):
        await ClientCheckInProcessor(db_session).process(job)

    assert await chat_service.transcript(order.id) == []


async def test_requirements_change_posts_library_change_request_once(
    db_session: AsyncSession, chat_service: ChatService, make_order: MakeOrder
) -> None:
    order = await make_order(OrderStatus.IN_PROGRESS, persona=Persona.CHANGES_REQUIREMENTS)
    [job] = await jobs_of(db_session, "requirements_change")

    with freeze_time(NOW + timedelta(days=1, hours=20)):
        await RequirementsChangeProcessor(db_session).process(job)
        await RequirementsChangeProcessor(db_session).process(job)

    [message] = await chat_service.transcript(order.id)
    assert message.role == MessageRole.CLIENT
    assert message.content == "Please add a gallery page"
    assert message.idempotency_key == "requirements_change"


async def test_requirements_change_skipped_when_not_in_progress(
    db_session: AsyncSession, chat_service: ChatService, make_order: MakeOrder
) -> None:
    order = await make_order(OrderStatus.DELIVERED, persona=Persona.CHANGES_REQUIREMENTS)
    [job] = await jobs_of(db_session, "requirements_change")

    with freeze_time(NOW + timedelta(days=2)):
        await RequirementsChangeProcessor(db_session).process(job)

    assert await chat_service.transcript(order.id) == []


async def test_expire_after_grace_marks_expired(
    order_service: OrderService, make_order: MakeOrder, run_worker: RunWorker
) -> None:
    order = await make_order(OrderStatus.IN_PROGRESS)
    when = NOW + timedelta(days=4) + GRACE

    with freeze_time(when):
        await run_worker(when)

    expired = await order_service.get_by_id(order.id)
    assert (expired.status, expired.fail_reason) == (OrderStatus.EXPIRED, FailReason.EXPIRED)


@pytest.mark.parametrize("status", [OrderStatus.DELIVERED, OrderStatus.FAILED, OrderStatus.EXPIRED])
async def test_expire_skips_orders_that_are_not_in_progress(
    db_session: AsyncSession,
    order_service: OrderService,
    make_order: MakeOrder,
    run_worker: RunWorker,
    status: OrderStatus,
) -> None:
    order = await make_order(OrderStatus.IN_PROGRESS)
    if status == OrderStatus.FAILED:
        await order_service.transition(
            order.id, OrderStatus.FAILED, fail_reason=FailReason.STACK_MISMATCH
        )
    else:
        await order_service.transition(order.id, status)
    when = NOW + timedelta(days=4) + GRACE

    with freeze_time(when):
        await run_worker(when)

    assert (await order_service.get_by_id(order.id)).status == status
    [job] = await jobs_of(db_session, "order_expire")
    assert job.status == JobStatus.COMPLETED


async def test_expire_skips_delivered_order(
    order_service: OrderService, make_order: MakeOrder, run_worker: RunWorker
) -> None:
    order = await make_order(OrderStatus.DELIVERED)
    when = NOW + timedelta(days=4) + GRACE

    with freeze_time(when):
        await run_worker(when)

    assert (await order_service.get_by_id(order.id)).status == OrderStatus.DELIVERED
