from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from src.modules.users.google_client import GoogleClient
from src.modules.users.repository import UserRepository, UserTokenRepository
from src.modules.users.schemas import GoogleProfile
from src.modules.users.service import AuthService, UserService


@pytest.fixture
def google_profile() -> GoogleProfile:
    return GoogleProfile(
        id="google-123",
        email="ada@example.com",
        verified_email=True,
        name="Ada",
        picture="https://pic/1.png",
    )


@pytest.fixture
def google_client(google_profile: GoogleProfile) -> AsyncMock:
    client = AsyncMock(spec=GoogleClient)
    client.fetch_profile.return_value = google_profile
    return client


@pytest.fixture
def user_repo(db_session: AsyncSession) -> UserRepository:
    return UserRepository(db_session)


@pytest.fixture
def token_repo(db_session: AsyncSession) -> UserTokenRepository:
    return UserTokenRepository(db_session)


@pytest.fixture
def auth_service(
    db_session: AsyncSession,
    user_repo: UserRepository,
    token_repo: UserTokenRepository,
    google_client: AsyncMock,
) -> AuthService:
    return AuthService(db_session, user_repo, token_repo, google_client)


@pytest.fixture
def user_service(db_session: AsyncSession, user_repo: UserRepository) -> UserService:
    return UserService(db_session, user_repo)
