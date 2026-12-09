from __future__ import annotations

import uuid

from beartype import beartype
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.text import without_nul
from src.modules.profiles.exceptions import ProfileInvalid
from src.modules.profiles.models import Grade, Profile, Specialty
from src.modules.profiles.repository import ProfileRepository
from src.modules.profiles.schemas import ProfileUpdate

DEMO_PROFILE = ProfileUpdate(
    grade=Grade.JUNIOR,
    specialty=Specialty.WEB_DEVELOPER,
    stacks=["html", "css", "javascript", "vue", "nuxt", "react", "next"],
    bio="Demo account for trying the simulator.",
    email_notifications=False,
)


def normalize_stacks(stacks: list[str]) -> list[str]:
    cleaned = (without_nul(stack).strip().lower() for stack in stacks)
    return list(dict.fromkeys(stack for stack in cleaned if stack))


@beartype
class ProfileService:
    def __init__(self, session: AsyncSession, repository: ProfileRepository) -> None:
        self.session = session
        self.repository = repository

    async def get(self, user_id: uuid.UUID) -> Profile | None:
        return await self.repository.get_by_user(user_id)

    async def upsert(self, user_id: uuid.UUID, data: ProfileUpdate) -> Profile:
        stacks = normalize_stacks(data.stacks)
        if not stacks:
            raise ProfileInvalid("At least one stack is required")
        profile = await self.repository.upsert(
            user_id,
            data.grade,
            data.specialty,
            stacks,
            without_nul(data.bio),
            data.email_notifications,
        )
        await self.session.commit()
        return profile

    async def ensure_demo_profile(self, user_id: uuid.UUID) -> None:
        """Give the shared demo account a ready profile; never overwrite one it already has."""
        if await self.get(user_id) is None:
            await self.upsert(user_id, DEMO_PROFILE)
