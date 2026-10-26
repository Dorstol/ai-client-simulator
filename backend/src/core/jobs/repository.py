from __future__ import annotations

import uuid
from datetime import datetime

from beartype import beartype
from sqlalchemy import select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.jobs.models import Job, JobStatus

DEPENDENCIES_COMPLETED = text(
    "NOT EXISTS ("
    "SELECT 1 FROM jsonb_array_elements_text(jobs.dependent_on_jobs) AS dep(id) "
    "WHERE NOT EXISTS ("
    "SELECT 1 FROM jobs d WHERE d.id::text = dep.id AND d.status = 'completed'))"
)


@beartype
class JobRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def enqueue(
        self,
        type: str,
        input_data: dict[str, object],
        run_at: datetime,
        dedupe_key: str | None,
        dependent_on: list[uuid.UUID] | None,
    ) -> Job:
        statement = (
            insert(Job)
            .values(
                type=type,
                input_data=input_data,
                run_at=run_at,
                dedupe_key=dedupe_key,
                dependent_on_jobs=[str(dep) for dep in dependent_on] if dependent_on else None,
            )
            .on_conflict_do_nothing(index_elements=[Job.dedupe_key])
            .returning(Job)
            .execution_options(populate_existing=True)
        )
        job = (await self.session.scalars(statement)).one_or_none()
        if job is None:
            job = await self.session.scalar(
                select(Job)
                .where(Job.dedupe_key == dedupe_key)
                .execution_options(populate_existing=True)
            )
            assert job is not None
        await self.session.flush()
        return job

    async def pick_next(self, now: datetime) -> Job | None:
        job = await self.session.scalar(
            select(Job)
            .where(
                Job.status == JobStatus.QUEUED,
                Job.is_active.is_(True),
                Job.run_at <= now,
                (Job.next_retry_at.is_(None)) | (Job.next_retry_at <= now),
                DEPENDENCIES_COMPLETED,
            )
            .order_by(Job.run_at, Job.created_at)
            .limit(1)
            .execution_options(populate_existing=True)
        )
        if job is not None:
            job.status = JobStatus.IN_PROGRESS
            await self.session.flush()
        return job

    async def requeue_in_progress(self) -> int:
        result = await self.session.execute(
            update(Job)
            .where(Job.status == JobStatus.IN_PROGRESS)
            .values(status=JobStatus.QUEUED)
            .execution_options(synchronize_session="fetch")
        )
        await self.session.flush()
        return int(result.rowcount)  # type: ignore[attr-defined]
