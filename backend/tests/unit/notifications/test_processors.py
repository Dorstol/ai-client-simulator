from __future__ import annotations

import uuid
from collections.abc import AsyncGenerator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from freezegun import freeze_time
from sqlalchemy.ext.asyncio import AsyncSession
from src.core.jobs.models import Job, JobStatus
from src.core.jobs.processors import PROCESSOR_MAP, BaseProcessor
from src.core.jobs.service import JobService
from src.core.jobs.worker import Worker
from src.core.llm import LLMClient
from src.modules.chat.client_agent import ClientAgent
from src.modules.chat.models import MessageRole
from src.modules.chat.processors import ClientReplyProcessor
from src.modules.chat.service import CLIENT_REPLY_JOB, NOTIFY_CLIENT_MESSAGE_JOB, ChatService
from src.modules.notifications.processors import (
    DeadlineReminderProcessor,
    NotifyClientMessageProcessor,
)
from src.modules.orders.models import OrderStatus
from src.modules.orders.service import DEADLINE_REMINDER_JOB

from tests.unit.chat.conftest import jobs_of_type, reply_json
from tests.unit.notifications.conftest import NOW, MakeOrder

SENTINEL = "zq-sentinel-secret-message-text"


async def enqueue(job_service: JobService, job_type: str, data: dict[str, object], key: str) -> Job:
    return await job_service.enqueue(job_type, data, run_at=NOW, dedupe_key=key)


async def client_message_job(
    chat_service: ChatService,
    job_service: JobService,
    order_id: uuid.UUID,
    *,
    role: MessageRole = MessageRole.CLIENT,
    delay_seconds: int = 0,
) -> tuple[Job, uuid.UUID]:
    if role == MessageRole.CLIENT:
        message = await chat_service.post_client_message(
            order_id, SENTINEL, now=NOW, delay_seconds=delay_seconds
        )
    elif role == MessageRole.SYSTEM:
        message = await chat_service.post_system_message(order_id, SENTINEL, now=NOW)
    else:
        order = await chat_service.order_service.get_by_id(order_id)
        message = await chat_service.send_user_message(order_id, order.user_id, SENTINEL, now=NOW)
    job = await enqueue(
        job_service,
        "manual_notify",
        {"message_id": str(message.id), "order_id": str(order_id)},
        f"manual:{message.id}",
    )
    return job, message.id


def test_worker_module_registers_notification_processors() -> None:
    import src.worker  # noqa: F401  # pyright: ignore[reportUnusedImport]

    assert PROCESSOR_MAP[NOTIFY_CLIENT_MESSAGE_JOB] is NotifyClientMessageProcessor
    assert PROCESSOR_MAP[DEADLINE_REMINDER_JOB] is DeadlineReminderProcessor


async def test_client_message_notification_is_sent_without_message_text(
    db_session: AsyncSession,
    chat_service: ChatService,
    job_service: JobService,
    make_order: MakeOrder,
    sender: AsyncMock,
) -> None:
    order = await make_order()
    job, _ = await client_message_job(chat_service, job_service, order.id)

    with freeze_time(NOW):
        result = await NotifyClientMessageProcessor(db_session, sender).process(job)

    assert result.next_jobs == []
    sender.send.assert_awaited_once()
    assert SENTINEL not in " ".join(sender.send.await_args.args)


@pytest.mark.parametrize("role", [MessageRole.SYSTEM, MessageRole.USER])
async def test_non_client_messages_do_not_notify(
    db_session: AsyncSession,
    chat_service: ChatService,
    job_service: JobService,
    make_order: MakeOrder,
    sender: AsyncMock,
    role: MessageRole,
) -> None:
    order = await make_order()
    job, _ = await client_message_job(chat_service, job_service, order.id, role=role)

    with freeze_time(NOW):
        await NotifyClientMessageProcessor(db_session, sender).process(job)

    sender.send.assert_not_awaited()


async def test_missing_message_is_skipped(
    db_session: AsyncSession, job_service: JobService, make_order: MakeOrder, sender: AsyncMock
) -> None:
    order = await make_order()
    job = await enqueue(
        job_service,
        NOTIFY_CLIENT_MESSAGE_JOB,
        {"message_id": str(uuid.uuid4()), "order_id": str(order.id)},
        "missing",
    )

    with freeze_time(NOW):
        result = await NotifyClientMessageProcessor(db_session, sender).process(job)

    assert result.next_jobs == []
    sender.send.assert_not_awaited()


async def test_closed_order_does_not_notify(
    db_session: AsyncSession,
    chat_service: ChatService,
    job_service: JobService,
    make_order: MakeOrder,
    sender: AsyncMock,
) -> None:
    order = await make_order()
    job, _ = await client_message_job(chat_service, job_service, order.id)
    await chat_service.order_service.transition(order.id, OrderStatus.EXPIRED)

    with freeze_time(NOW):
        await NotifyClientMessageProcessor(db_session, sender).process(job)

    sender.send.assert_not_awaited()


async def test_message_not_yet_delivered_is_requeued_for_deliver_at(
    db_session: AsyncSession,
    chat_service: ChatService,
    job_service: JobService,
    make_order: MakeOrder,
    sender: AsyncMock,
) -> None:
    order = await make_order()
    job, message_id = await client_message_job(
        chat_service, job_service, order.id, delay_seconds=300
    )
    deliver_at = NOW + timedelta(seconds=300)

    with freeze_time(NOW + timedelta(seconds=200)):
        result = await NotifyClientMessageProcessor(db_session, sender).process(job)

    sender.send.assert_not_awaited()
    [next_job] = result.next_jobs
    assert next_job.type == NOTIFY_CLIENT_MESSAGE_JOB
    assert next_job.run_at == deliver_at
    assert next_job.input_data == {"message_id": str(message_id), "order_id": str(order.id)}
    assert next_job.dedupe_key == f"notify_msg:{message_id}:{deliver_at.isoformat()}"


async def test_replayed_notification_job_sends_one_email(
    db_session: AsyncSession,
    chat_service: ChatService,
    job_service: JobService,
    make_order: MakeOrder,
    sender: AsyncMock,
) -> None:
    order = await make_order()
    job, _ = await client_message_job(chat_service, job_service, order.id)
    processor = NotifyClientMessageProcessor(db_session, sender)

    with freeze_time(NOW):
        await processor.process(job)
        await processor.process(job)

    sender.send.assert_awaited_once()


@pytest.mark.parametrize(
    ("status", "expected"),
    [(OrderStatus.IN_PROGRESS, 1), (OrderStatus.NEGOTIATING, 0), (OrderStatus.DELIVERED, 0)],
)
async def test_deadline_reminder_only_for_in_progress_orders(
    db_session: AsyncSession,
    job_service: JobService,
    make_order: MakeOrder,
    sender: AsyncMock,
    status: OrderStatus,
    expected: int,
) -> None:
    order = await make_order(status)
    job = await enqueue(job_service, "manual_reminder", {"order_id": str(order.id)}, "rem")

    with freeze_time(NOW):
        await DeadlineReminderProcessor(db_session, sender).process(job)
        await DeadlineReminderProcessor(db_session, sender).process(job)

    assert sender.send.await_count == expected


async def test_delayed_client_message_notifies_at_deliver_at_not_before(
    db_session: AsyncSession,
    chat_service: ChatService,
    make_order: MakeOrder,
    sender: AsyncMock,
) -> None:
    order = await make_order()
    llm = AsyncMock(spec=LLMClient)
    llm.complete.return_value = reply_json("Sounds good.", delay_seconds=120)

    class TestReplyProcessor(ClientReplyProcessor):
        def __init__(self, session: AsyncSession) -> None:
            super().__init__(session, agent=ClientAgent(llm))

    class TestNotifyProcessor(NotifyClientMessageProcessor):
        def __init__(self, session: AsyncSession) -> None:
            super().__init__(session, sender)

    @asynccontextmanager
    async def same_session() -> AsyncGenerator[AsyncSession]:
        yield db_session

    processors: dict[str, type[BaseProcessor]] = {
        CLIENT_REPLY_JOB: TestReplyProcessor,
        NOTIFY_CLIENT_MESSAGE_JOB: TestNotifyProcessor,
    }

    async def run(now: datetime) -> None:
        def factory() -> AbstractAsyncContextManager[AsyncSession]:
            return same_session()

        worker = Worker(factory, processors=processors, clock=lambda: now)
        with freeze_time(now):
            while await worker.run_once(now):
                pass

    await chat_service.send_user_message(order.id, order.user_id, "Hello", now=NOW)
    await run(NOW)
    [reply] = [m for m in await chat_service.transcript(order.id) if m.role == MessageRole.CLIENT]
    assert reply.deliver_at == NOW + timedelta(seconds=120)

    await run(NOW + timedelta(seconds=119))
    sender.send.assert_not_awaited()

    await run(NOW + timedelta(seconds=120))
    sender.send.assert_awaited_once()
    [notify_job] = await jobs_of_type(db_session, NOTIFY_CLIENT_MESSAGE_JOB)
    assert notify_job.status == JobStatus.COMPLETED
