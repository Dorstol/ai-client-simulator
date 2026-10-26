from __future__ import annotations

import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from src.modules.profiles.repository import ProfileRepository
from src.modules.profiles.service import ProfileService
from src.modules.users.repository import UserRepository


@pytest.fixture
def profile_repo(db_session: AsyncSession) -> ProfileRepository:
    return ProfileRepository(db_session)


@pytest.fixture
def profile_service(db_session: AsyncSession, profile_repo: ProfileRepository) -> ProfileService:
    return ProfileService(db_session, profile_repo)


@pytest.fixture
async def sample_user_id(db_session: AsyncSession) -> uuid.UUID:
    user = await UserRepository(db_session).upsert_by_email(
        "ada@example.com", "Ada", None, "google-123"
    )
    return user.id
