from __future__ import annotations

import uuid
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from src.core.jobs.repository import JobRepository
from src.core.jobs.service import JobService
from src.modules.feed.service import FeedService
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

type MakeEntry = Callable[..., Coroutine[None, None, LibraryOrder]]
type MakeProfiledUser = Callable[..., Coroutine[None, None, uuid.UUID]]


@pytest.fixture
def library_service(db_session: AsyncSession) -> LibraryService:
    return LibraryService(db_session, LibraryRepository(db_session))


@pytest.fixture
def profile_service(db_session: AsyncSession) -> ProfileService:
    return ProfileService(db_session, ProfileRepository(db_session))


@pytest.fixture
def order_service(
    db_session: AsyncSession, library_service: LibraryService, profile_service: ProfileService
) -> OrderService:
    return OrderService(
        db_session,
        OrderRepository(db_session),
        library_service,
        profile_service,
        JobService(db_session, JobRepository(db_session)),
        QuotaService(db_session, SubscriptionRepository(db_session)),
    )


@pytest.fixture
def feed_service(
    library_service: LibraryService, order_service: OrderService, profile_service: ProfileService
) -> FeedService:
    return FeedService(library_service, order_service, profile_service)


@pytest.fixture
def make_user(db_session: AsyncSession, profile_service: ProfileService) -> MakeProfiledUser:
    async def _make(
        email: str = "ada@example.com",
        *,
        grade: Grade | None = Grade.JUNIOR_PLUS,
        stacks: list[str] | None = None,
    ) -> uuid.UUID:
        user = await UserRepository(db_session).upsert_by_email(email, "Name", None, email)
        if grade is not None:
            await profile_service.upsert(
                user.id,
                ProfileUpdate(
                    grade=grade,
                    specialty=Specialty.WEB_DEVELOPER,
                    stacks=stacks or ["python", "html"],
                ),
            )
        return user.id

    return _make


@pytest.fixture
async def user_id(make_user: MakeProfiledUser) -> uuid.UUID:
    return await make_user()


@pytest.fixture
def make_entry(db_session: AsyncSession) -> MakeEntry:
    async def _make(
        slug: str,
        *,
        specialty: str = "web_developer",
        stacks: list[str] | None = None,
        difficulty: Difficulty = Difficulty.EASY,
        budget_min_cents: int = 5000,
        budget_max_cents: int = 15000,
        deadline_days: int = 5,
        active: bool = True,
    ) -> LibraryOrder:
        entry = LibraryOrder(
            slug=slug,
            specialty=specialty,
            stacks=stacks or ["python"],
            difficulty=difficulty,
            budget_min_cents=budget_min_cents,
            budget_max_cents=budget_max_cents,
            deadline_days=deadline_days,
            title_template="Site for {business}",
            brief_template="We are {business}. Please build a site. It must be fast.",
            placeholders={"business": ["a bakery", "a gym", "a florist", "a cafe"]},
            persona=Persona.POLITE,
            gotchas=[],
            checklist=[],
            active=active,
        )
        db_session.add(entry)
        await db_session.flush()
        return entry

    return _make
