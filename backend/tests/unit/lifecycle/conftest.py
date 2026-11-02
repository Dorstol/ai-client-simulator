from __future__ import annotations

import uuid
from collections.abc import AsyncGenerator, Callable, Coroutine
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from src.core.jobs.models import Job
from src.core.jobs.processors import PROCESSOR_MAP, BaseProcessor, ProcessorResult
from src.core.jobs.repository import JobRepository
from src.core.jobs.service import JobService
from src.core.jobs.worker import Worker
from src.modules.chat.repository import ChatRepository
from src.modules.chat.service import CLIENT_REPLY_JOB, NOTIFY_CLIENT_MESSAGE_JOB, ChatService
from src.modules.library.models import Persona
from src.modules.library.repository import LibraryRepository
from src.modules.library.service import LibraryService
from src.modules.lifecycle import processors as lifecycle_processors  # noqa: F401  # pyright: ignore[reportUnusedImport]
from src.modules.lifecycle.service import LifecycleService
from src.modules.orders.models import Order, OrderStatus
from src.modules.orders.repository import OrderRepository
from src.modules.orders.service import OrderService
from src.modules.profiles.models import Grade, Specialty
from src.modules.profiles.repository import ProfileRepository
from src.modules.profiles.schemas import ProfileUpdate
from src.modules.profiles.service import ProfileService
from src.modules.subscriptions.repository import SubscriptionRepository
from src.modules.subscriptions.service import QuotaService
from src.modules.users.repository import UserRepository
from src.modules.users.service import UserService

from tests.unit.chat.conftest import NOW, make_library_entry

__all__ = ["NOW"]

LIFECYCLE_JOB_TYPES = (
    "client_patience",
    "client_check_in",
    "requirements_change",
    "order_expire",
)

type MakeOrder = Callable[..., Coroutine[None, None, Order]]
type RunWorker = Callable[[datetime], Coroutine[None, None, int]]


class NoopProcessor(BaseProcessor):
    async def process(self, job: Job) -> ProcessorResult:
        return ProcessorResult()


@pytest.fixture
def job_service(db_session: AsyncSession) -> JobService:
    return JobService(db_session, JobRepository(db_session))


@pytest.fixture
def library_service(db_session: AsyncSession) -> LibraryService:
    return LibraryService(db_session, LibraryRepository(db_session))


@pytest.fixture
def profile_service(db_session: AsyncSession) -> ProfileService:
    return ProfileService(db_session, ProfileRepository(db_session))


@pytest.fixture
def order_service(
    db_session: AsyncSession,
    library_service: LibraryService,
    profile_service: ProfileService,
    job_service: JobService,
) -> OrderService:
    return OrderService(
        db_session,
        OrderRepository(db_session),
        library_service,
        profile_service,
        job_service,
        QuotaService(db_session, SubscriptionRepository(db_session)),
    )


@pytest.fixture
def chat_service(
    db_session: AsyncSession,
    order_service: OrderService,
    library_service: LibraryService,
    job_service: JobService,
) -> ChatService:
    return ChatService(
        db_session, ChatRepository(db_session), order_service, library_service, job_service
    )


@pytest.fixture
def user_service(db_session: AsyncSession) -> UserService:
    return UserService(db_session, UserRepository(db_session))


@pytest.fixture
def lifecycle_service(
    order_service: OrderService,
    chat_service: ChatService,
    library_service: LibraryService,
    user_service: UserService,
) -> LifecycleService:
    return LifecycleService(order_service, chat_service, library_service, user_service)


@pytest.fixture
async def user_id(db_session: AsyncSession, profile_service: ProfileService) -> uuid.UUID:
    user = await UserRepository(db_session).upsert_by_email("ada@example.com", "Ada", None, "g-1")
    await profile_service.upsert(
        user.id,
        ProfileUpdate(grade=Grade.JUNIOR, specialty=Specialty.WEB_DEVELOPER, stacks=["html"]),
    )
    return user.id


@pytest.fixture
def make_order(
    db_session: AsyncSession, order_service: OrderService, user_id: uuid.UUID
) -> MakeOrder:
    async def _make(
        status: OrderStatus = OrderStatus.NEGOTIATING,
        *,
        persona: Persona = Persona.POLITE,
        days: int = 4,
    ) -> Order:
        entry = make_library_entry(persona)
        db_session.add(entry)
        await db_session.flush()
        order = await order_service.apply(user_id, entry.id, now=NOW)
        if status == OrderStatus.APPLIED:
            return order
        order = await order_service.transition(order.id, OrderStatus.NEGOTIATING)
        if status == OrderStatus.NEGOTIATING:
            return order
        order = await order_service.record_terms(
            order.id, user_id, price_cents=9000, deadline_days=days, scope="Landing"
        )
        if status == OrderStatus.AGREED:
            return order
        order = await order_service.confirm_agreement(order.id, user_id, now=NOW)
        if status == OrderStatus.IN_PROGRESS:
            return order
        return await order_service.transition(order.id, status)

    return _make


@pytest.fixture
def run_worker(db_session: AsyncSession) -> RunWorker:
    @asynccontextmanager
    async def same_session() -> AsyncGenerator[AsyncSession]:
        yield db_session

    async def _run(now: datetime) -> int:
        def session_factory() -> AbstractAsyncContextManager[AsyncSession]:
            return same_session()

        processors = {name: PROCESSOR_MAP[name] for name in LIFECYCLE_JOB_TYPES}
        processors[CLIENT_REPLY_JOB] = NoopProcessor
        processors[NOTIFY_CLIENT_MESSAGE_JOB] = NoopProcessor
        worker = Worker(session_factory, processors=processors, clock=lambda: now)
        executed = 0
        while await worker.run_once(now):
            executed += 1
        return executed

    return _run
