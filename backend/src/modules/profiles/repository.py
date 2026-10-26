from __future__ import annotations

import uuid

from beartype import beartype
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.profiles.models import Grade, Profile, Specialty


@beartype
class ProfileRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_user(self, user_id: uuid.UUID) -> Profile | None:
        return await self.session.scalar(select(Profile).where(Profile.user_id == user_id))

    async def upsert(
        self,
        user_id: uuid.UUID,
        grade: Grade,
        specialty: Specialty,
        stacks: list[str],
        bio: str,
        email_notifications: bool,
    ) -> Profile:
        values = {
            "grade": grade,
            "specialty": specialty,
            "stacks": stacks,
            "bio": bio,
            "email_notifications": email_notifications,
        }
        statement = (
            insert(Profile)
            .values(user_id=user_id, **values)
            .on_conflict_do_update(
                index_elements=[Profile.user_id], set_=values | {"updated_at": func.now()}
            )
            .returning(Profile)
            .execution_options(populate_existing=True)
        )
        profile = (await self.session.scalars(statement)).one()
        await self.session.flush()
        return profile
