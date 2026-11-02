from __future__ import annotations

import json
import uuid
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from src.core.jobs.models import Job
from src.core.jobs.repository import JobRepository
from src.core.jobs.service import JobService
from src.core.llm import LLMClient
from src.modules.chat.client_agent import ClientAgent
from src.modules.chat.repository import ChatRepository
from src.modules.chat.service import ChatService
from src.modules.library.models import Difficulty, LibraryOrder, Persona
from src.modules.library.repository import LibraryRepository
from src.modules.library.service import LibraryService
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

NOW = datetime(2026, 10, 26, 12, 0, tzinfo=UTC)

BUDGET_MIN_CENTS = 12000
BUDGET_MAX_CENTS = 20000
DEADLINE_DAYS = 7
BRIEF_TEMPLATE = "We are {business}. We need a landing page with a booking form."
GOTCHAS = [
    "The logo files arrive only after the first draft",
    "The booking form must also send an SMS to the owner",
]
CHECKLIST: list[dict[str, object]] = [
    {
        "id": "zx-hero-contrast-check",
        "description": "Quokka-violet hero banner passes the contrast audit",
        "kind": "auto",
        "scenario": "scenario_hero_contrast_zx",
        "args": {"selector": "#zx-hero-banner"},
    },
    {
        "id": "zx-tone-review",
        "description": "Copy mentions the marmalade guarantee",
        "kind": "ai",
    },
]
CHECKLIST_STRINGS = [
    "zx-hero-contrast-check",
    "Quokka-violet hero banner passes the contrast audit",
    "scenario_hero_contrast_zx",
    "#zx-hero-banner",
    "zx-tone-review",
    "marmalade guarantee",
]

PATH_TO: dict[OrderStatus, list[OrderStatus]] = {
    OrderStatus.APPLIED: [],
    OrderStatus.NEGOTIATING: [OrderStatus.NEGOTIATING],
    OrderStatus.AGREED: [OrderStatus.NEGOTIATING, OrderStatus.AGREED],
    OrderStatus.IN_PROGRESS: [OrderStatus.NEGOTIATING, OrderStatus.AGREED, OrderStatus.IN_PROGRESS],
    OrderStatus.DELIVERED: [
        OrderStatus.NEGOTIATING,
        OrderStatus.AGREED,
        OrderStatus.IN_PROGRESS,
        OrderStatus.DELIVERED,
    ],
    OrderStatus.EXPIRED: [OrderStatus.EXPIRED],
}

type MakeOrder = Callable[..., Coroutine[None, None, Order]]
type MakeUser = Callable[..., Coroutine[None, None, uuid.UUID]]


def make_library_entry(
    persona: Persona = Persona.POLITE, slug: str = "bakery-landing"
) -> LibraryOrder:
    return LibraryOrder(
        slug=slug,
        specialty="web_developer",
        stacks=["html"],
        difficulty=Difficulty.EASY,
        budget_min_cents=BUDGET_MIN_CENTS,
        budget_max_cents=BUDGET_MAX_CENTS,
        deadline_days=DEADLINE_DAYS,
        title_template="Landing page for {business}",
        brief_template=BRIEF_TEMPLATE,
        placeholders={"business": ["Sunrise Bakery"]},
        persona=persona,
        gotchas=list(GOTCHAS),
        checklist=[dict(item) for item in CHECKLIST],
        change_request="Please add a gallery page"
        if persona is Persona.CHANGES_REQUIREMENTS
        else None,
        active=True,
    )


def make_transient_order(status: OrderStatus = OrderStatus.NEGOTIATING) -> Order:
    return Order(
        id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        library_order_id=uuid.uuid4(),
        status=status,
        client_name="Morgan Hayes",
        title="Landing page for Sunrise Bakery",
        brief="We are Sunrise Bakery. We need a landing page with a booking form.",
    )


def reply_json(
    text: str = "Sounds good, tell me more.",
    delay_seconds: int = 60,
    agreed_terms: dict[str, object] | None = None,
) -> str:
    return json.dumps({"text": text, "delay_seconds": delay_seconds, "agreed_terms": agreed_terms})


@pytest.fixture
def llm() -> AsyncMock:
    mock = AsyncMock(spec=LLMClient)
    mock.complete.return_value = reply_json()
    return mock


@pytest.fixture
def agent(llm: AsyncMock) -> ClientAgent:
    return ClientAgent(llm)


@pytest.fixture
def library_service(db_session: AsyncSession) -> LibraryService:
    return LibraryService(db_session, LibraryRepository(db_session))


@pytest.fixture
def profile_service(db_session: AsyncSession) -> ProfileService:
    return ProfileService(db_session, ProfileRepository(db_session))


@pytest.fixture
def job_service(db_session: AsyncSession) -> JobService:
    return JobService(db_session, JobRepository(db_session))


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
def chat_repo(db_session: AsyncSession) -> ChatRepository:
    return ChatRepository(db_session)


@pytest.fixture
def chat_service(
    db_session: AsyncSession,
    chat_repo: ChatRepository,
    order_service: OrderService,
    library_service: LibraryService,
    job_service: JobService,
    agent: ClientAgent,
) -> ChatService:
    return ChatService(
        db_session, chat_repo, order_service, library_service, job_service, agent=agent
    )


@pytest.fixture
def make_user(db_session: AsyncSession, profile_service: ProfileService) -> MakeUser:
    async def _make(email: str = "ada@example.com") -> uuid.UUID:
        user = await UserRepository(db_session).upsert_by_email(email, "Name", None, email)
        await profile_service.upsert(
            user.id,
            ProfileUpdate(grade=Grade.JUNIOR, specialty=Specialty.WEB_DEVELOPER, stacks=["html"]),
        )
        return user.id

    return _make


@pytest.fixture
async def user_id(make_user: MakeUser) -> uuid.UUID:
    return await make_user()


@pytest.fixture
def make_order(
    db_session: AsyncSession, order_service: OrderService, user_id: uuid.UUID
) -> MakeOrder:
    async def _make(
        status: OrderStatus = OrderStatus.APPLIED,
        *,
        persona: Persona = Persona.POLITE,
        owner_id: uuid.UUID | None = None,
        slug: str = "bakery-landing",
    ) -> Order:
        entry = make_library_entry(persona, slug)
        db_session.add(entry)
        await db_session.flush()
        order = await order_service.apply(owner_id or user_id, entry.id, now=NOW)
        for step in PATH_TO[status]:
            order = await order_service.transition(order.id, step)
        return order

    return _make


async def jobs_of_type(db_session: AsyncSession, job_type: str) -> list[Job]:
    statement = select(Job).where(Job.type == job_type).order_by(Job.created_at, Job.run_at)
    return list((await db_session.scalars(statement)).all())
