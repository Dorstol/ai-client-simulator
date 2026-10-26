from __future__ import annotations

import uuid
from collections.abc import AsyncGenerator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import datetime, timedelta
from unittest.mock import AsyncMock

from freezegun import freeze_time
from sqlalchemy.ext.asyncio import AsyncSession
from src.core.jobs.models import Job, JobStatus
from src.core.jobs.processors import PROCESSOR_MAP
from src.core.jobs.worker import Worker
from src.core.llm import LLMError
from src.modules.chat.client_agent import ClientAgent
from src.modules.chat.models import MessageRole
from src.modules.chat.processors import ClientReplyProcessor
from src.modules.chat.service import CLIENT_REPLY_JOB, NOTIFY_CLIENT_MESSAGE_JOB, ChatService
from src.modules.orders.models import OrderStatus

from tests.unit.chat.conftest import NOW, MakeOrder, jobs_of_type, reply_json

RUN_AT = NOW + timedelta(seconds=3)


async def queued_reply_job(
    chat_service: ChatService, db_session: AsyncSession, make_order: MakeOrder
) -> Job:
    order = await make_order(OrderStatus.NEGOTIATING)
    await chat_service.send_user_message(order.id, order.user_id, "Hello", now=NOW)
    [job] = await jobs_of_type(db_session, CLIENT_REPLY_JOB)
    return job


def test_worker_module_registers_client_reply_processor() -> None:
    import src.worker  # noqa: F401  # pyright: ignore[reportUnusedImport]

    assert PROCESSOR_MAP[CLIENT_REPLY_JOB] is ClientReplyProcessor


async def test_replay_of_same_client_reply_job_creates_one_message(
    chat_service: ChatService,
    db_session: AsyncSession,
    agent: ClientAgent,
    llm: AsyncMock,
    make_order: MakeOrder,
) -> None:
    job = await queued_reply_job(chat_service, db_session, make_order)
    llm.complete.return_value = reply_json("Hi! Tell me more.", delay_seconds=40)
    processor = ClientReplyProcessor(db_session, agent=agent)

    with freeze_time(RUN_AT):
        first = await processor.process(job)
        second = await processor.process(job)

    order_id = job.input_data["order_id"]
    assert isinstance(order_id, str)
    transcript = await chat_service.transcript(uuid.UUID(str(job.input_data["order_id"])))
    replies = [m for m in transcript if m.role == MessageRole.CLIENT]
    assert len(replies) == 1
    assert replies[0].deliver_at == RUN_AT + timedelta(seconds=40)
    assert first.result_data == second.result_data == {"reply_message_id": str(replies[0].id)}
    assert llm.complete.await_count == 1
    [notify] = await jobs_of_type(db_session, NOTIFY_CLIENT_MESSAGE_JOB)
    assert notify.dedupe_key == f"notify_msg:{replies[0].id}"
    assert notify.run_at == replies[0].deliver_at
    assert notify.input_data == {"message_id": str(replies[0].id), "order_id": order_id}


async def test_skipped_reply_reports_skip(
    chat_service: ChatService,
    db_session: AsyncSession,
    agent: ClientAgent,
    make_order: MakeOrder,
) -> None:
    job = await queued_reply_job(chat_service, db_session, make_order)
    job.input_data = {**job.input_data, "user_message_id": "00000000-0000-0000-0000-000000000000"}

    with freeze_time(RUN_AT):
        result = await ClientReplyProcessor(db_session, agent=agent).process(job)

    assert result.result_data == {"skipped": True}


async def test_llm_error_propagates_so_job_retries(
    chat_service: ChatService,
    db_session: AsyncSession,
    agent: ClientAgent,
    llm: AsyncMock,
    make_order: MakeOrder,
) -> None:
    job = await queued_reply_job(chat_service, db_session, make_order)
    llm.complete.side_effect = LLMError("Anthropic request failed: OverloadedError (status 529)")

    class Processor(ClientReplyProcessor):
        def __init__(self, session: AsyncSession) -> None:
            super().__init__(session, agent=agent)

    @asynccontextmanager
    async def same_session() -> AsyncGenerator[AsyncSession]:
        yield db_session

    def session_factory() -> AbstractAsyncContextManager[AsyncSession]:
        return same_session()

    def clock() -> datetime:
        return RUN_AT

    worker = Worker(
        session_factory,
        processors={CLIENT_REPLY_JOB: Processor},
        retry_intervals=[10, 30],
        clock=clock,
    )

    assert await worker.run_once(RUN_AT) is True

    await db_session.refresh(job)
    assert job.status == JobStatus.QUEUED
    assert job.retry_count == 1
    assert job.next_retry_at == RUN_AT + timedelta(seconds=10)
    assert job.error_message is not None and "LLMError" in job.error_message
    order_id = uuid.UUID(str(job.input_data["order_id"]))
    assert [m.role for m in await chat_service.transcript(order_id)] == [MessageRole.USER]
