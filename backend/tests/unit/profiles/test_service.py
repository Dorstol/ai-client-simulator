from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select, update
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


async def test_upsert_refreshes_updated_at_on_conflict(
    profile_service: ProfileService, sample_user_id: uuid.UUID, db_session: AsyncSession
) -> None:
    first = await profile_service.upsert(sample_user_id, make_update())
    past = datetime(2000, 1, 1, tzinfo=UTC)
    await db_session.execute(update(Profile).where(Profile.id == first.id).values(updated_at=past))

    second = await profile_service.upsert(sample_user_id, make_update(bio="Changed"))

    assert second.updated_at > past


async def test_upsert_removes_nul_characters_from_profile_text(
    profile_service: ProfileService, sample_user_id: uuid.UUID
) -> None:
    profile = await profile_service.upsert(
        sample_user_id, make_update(stacks=["py\x00thon"], bio="Hel\x00lo")
    )

    assert profile.stacks == ["python"]
    assert profile.bio == "Hello"


async def test_ensure_demo_profile_creates_once(
    profile_service: ProfileService, sample_user_id: uuid.UUID
) -> None:
    await profile_service.ensure_demo_profile(sample_user_id)
    await profile_service.upsert(sample_user_id, make_update(bio="edited"))
    await profile_service.ensure_demo_profile(sample_user_id)

    profile = await profile_service.get(sample_user_id)

    assert profile is not None
    assert profile.bio == "edited"
