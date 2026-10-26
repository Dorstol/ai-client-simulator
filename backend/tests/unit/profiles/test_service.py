from __future__ import annotations

import uuid

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from src.modules.profiles.exceptions import ProfileInvalid
from src.modules.profiles.models import Grade, Profile, Specialty
from src.modules.profiles.schemas import ProfileUpdate
from src.modules.profiles.service import ProfileService


def make_update(**overrides: object) -> ProfileUpdate:
    data: dict[str, object] = {
        "grade": Grade.JUNIOR,
        "specialty": Specialty.WEB_DEVELOPER,
        "stacks": ["python", "fastapi"],
        "bio": "Hello",
        "email_notifications": True,
    }
    return ProfileUpdate.model_validate(data | overrides)


async def test_get_returns_none_when_no_profile(
    profile_service: ProfileService, sample_user_id: uuid.UUID
) -> None:
    assert await profile_service.get(sample_user_id) is None


async def test_upsert_creates_then_updates_same_row(
    profile_service: ProfileService, sample_user_id: uuid.UUID, db_session: AsyncSession
) -> None:
    first = await profile_service.upsert(sample_user_id, make_update())
    second = await profile_service.upsert(
        sample_user_id,
        make_update(grade=Grade.JUNIOR_PLUS, stacks=["go"], bio="New", email_notifications=False),
    )

    count = await db_session.scalar(select(func.count()).select_from(Profile))
    assert count == 1
    assert second.id == first.id
    assert second.grade == Grade.JUNIOR_PLUS
    assert second.stacks == ["go"]
    assert second.bio == "New"
    assert second.email_notifications is False
    fetched = await profile_service.get(sample_user_id)
    assert fetched is not None and fetched.id == first.id


async def test_upsert_rejects_empty_stacks(
    profile_service: ProfileService, sample_user_id: uuid.UUID
) -> None:
    with pytest.raises(ProfileInvalid):
        await profile_service.upsert(sample_user_id, make_update(stacks=[]))


async def test_upsert_rejects_blank_only_stacks(
    profile_service: ProfileService, sample_user_id: uuid.UUID
) -> None:
    with pytest.raises(ProfileInvalid):
        await profile_service.upsert(sample_user_id, make_update(stacks=["  ", ""]))


async def test_stacks_are_normalized_lowercase_and_deduplicated(
    profile_service: ProfileService, sample_user_id: uuid.UUID
) -> None:
    profile = await profile_service.upsert(
        sample_user_id, make_update(stacks=[" Python ", "FastAPI", "python", "Vue", "fastapi"])
    )

    assert profile.stacks == ["python", "fastapi", "vue"]
