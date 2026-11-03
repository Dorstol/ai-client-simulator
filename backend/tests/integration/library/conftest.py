from __future__ import annotations

from collections.abc import AsyncGenerator, Callable, Coroutine
from contextlib import AbstractAsyncContextManager, asynccontextmanager

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from src.core.database import get_session
from src.main import app
from src.modules.profiles.models import Grade, Specialty
from src.modules.profiles.repository import ProfileRepository
from src.modules.profiles.schemas import ProfileUpdate
from src.modules.profiles.service import ProfileService
from src.modules.users.dependencies import require_user
from src.modules.users.models import User
from src.modules.users.repository import UserRepository

type SessionFactory = Callable[[], AbstractAsyncContextManager[AsyncSession]]
type FeedClient = Callable[[Grade, list[str]], AbstractAsyncContextManager[AsyncClient]]
type MakeUser = Callable[[Grade, list[str]], Coroutine[None, None, User]]


@pytest.fixture
def session_factory(db_session: AsyncSession) -> SessionFactory:
    """Hands the CLI the test session, so its commits stay inside the test's rollback."""

    @asynccontextmanager
    async def _factory() -> AsyncGenerator[AsyncSession]:
        yield db_session

    return _factory


@pytest.fixture
def make_user(db_session: AsyncSession) -> MakeUser:
    async def _make(grade: Grade, stacks: list[str]) -> User:
        email = f"{grade.value}-{'-'.join(stacks)}@example.com"
        user = await UserRepository(db_session).upsert_by_email(email, "Ada", None, email)
        await ProfileService(db_session, ProfileRepository(db_session)).upsert(
            user.id, ProfileUpdate(grade=grade, specialty=Specialty.WEB_DEVELOPER, stacks=stacks)
        )
        return user

    return _make


@pytest.fixture
def feed_client(db_session: AsyncSession, make_user: MakeUser) -> FeedClient:
    @asynccontextmanager
    async def _client(grade: Grade, stacks: list[str]) -> AsyncGenerator[AsyncClient]:
        user = await make_user(grade, stacks)

        async def override_session() -> AsyncGenerator[AsyncSession]:
            yield db_session

        app.dependency_overrides[get_session] = override_session
        app.dependency_overrides[require_user] = lambda: user
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
                yield c
        finally:
            app.dependency_overrides.clear()

    return _client
