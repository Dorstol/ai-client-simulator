from __future__ import annotations

import uuid
from datetime import UTC, datetime

from beartype import beartype
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.jobs.models import Job
from src.core.jobs.repository import JobRepository


@beartype
class JobService:
    def __init__(self, session: AsyncSession, repository: JobRepository) -> None:
        self.session = session
        self.repository = repository

    async def enqueue(
        self,
        type: str,
        input_data: dict[str, object],
        *,
        run_at: datetime | None = None,
        dedupe_key: str | None = None,
        dependent_on: list[uuid.UUID] | None = None,
        commit: bool = True,
    ) -> Job:
        job = await self.repository.enqueue(
            type, input_data, run_at or datetime.now(UTC), dedupe_key, dependent_on
        )
        if commit:
            await self.session.commit()
        return job
