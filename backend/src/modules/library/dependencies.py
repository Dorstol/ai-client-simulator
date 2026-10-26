from __future__ import annotations

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import get_session
from src.modules.library.repository import LibraryRepository
from src.modules.library.service import LibraryService


async def get_library_service(session: AsyncSession = Depends(get_session)) -> LibraryService:
    return LibraryService(session, LibraryRepository(session))
