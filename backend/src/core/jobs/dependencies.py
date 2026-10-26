from __future__ import annotations

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import get_session
from src.core.jobs.repository import JobRepository
from src.core.jobs.service import JobService


async def get_job_service(session: AsyncSession = Depends(get_session)) -> JobService:
    return JobService(session, JobRepository(session))
