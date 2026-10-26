from __future__ import annotations

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import get_session
from src.modules.profiles.repository import ProfileRepository
from src.modules.profiles.service import ProfileService


async def get_profile_service(session: AsyncSession = Depends(get_session)) -> ProfileService:
    return ProfileService(session, ProfileRepository(session))
