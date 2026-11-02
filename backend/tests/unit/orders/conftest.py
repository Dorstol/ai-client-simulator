from __future__ import annotations

import uuid
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from src.core.jobs.repository import JobRepository
from src.core.jobs.service import JobService
from src.modules.library.models import Difficulty, LibraryOrder, Persona
from src.modules.library.repository import LibraryRepository
from src.modules.library.service import LibraryService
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

type MakeLibraryOrder = Callable[..., Coroutine[None, None, LibraryOrder]]
type MakeUser = Callable[..., Coroutine[None, None, uuid.UUID]]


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
def order_repo(db_session: AsyncSession) -> OrderRepository:
    return OrderRepository(db_session)


@pytest.fixture
def quota_service(db_session: AsyncSession) -> QuotaService:
    return QuotaService(db_session, SubscriptionRepository(db_session))


@pytest.fixture
def order_service(
    db_session: AsyncSession,
    order_repo: OrderRepository,
    library_service: LibraryService,
    profile_service: ProfileService,
    job_service: JobService,
    quota_service: QuotaService,
) -> OrderService:
    return OrderService(
        db_session, order_repo, library_service, profile_service, job_service, quota_service
    )


@pytest.fixture
def make_user(db_session: AsyncSession, profile_service: ProfileService) -> MakeUser:
    async def _make(email: str, *, with_profile: bool = True) -> uuid.UUID:
        user = await UserRepository(db_session).upsert_by_email(email, "Name", None, email)
        if with_profile:
            await profile_service.upsert(
                user.id,
                ProfileUpdate(grade=Grade.JUNIOR, specialty=Specialty.WEB_DEVELOPER, stacks=["x"]),
            )
        return user.id

    return _make


@pytest.fixture
async def user_id(make_user: MakeUser) -> uuid.UUID:
    return await make_user("ada@example.com")


@pytest.fixture
def make_library_order(db_session: AsyncSession) -> MakeLibraryOrder:
    async def _make(
        slug: str = "landing",
        *,
        active: bool = True,
        persona: Persona = Persona.POLITE,
        change_request: str | None = None,
    ) -> LibraryOrder:
        entry = LibraryOrder(
            slug=slug,
            specialty="web_developer",
            stacks=["html"],
            difficulty=Difficulty.EASY,
            budget_min_cents=5000,
            budget_max_cents=15000,
            deadline_days=5,
            title_template="Landing for {business}",
            brief_template="We are {business}. Please build a site.",
            placeholders={"business": ["a bakery", "a gym"]},
            persona=persona,
            change_request=change_request,
            gotchas=[],
            checklist=[],
            active=active,
        )
        db_session.add(entry)
        await db_session.flush()
        return entry

    return _make
