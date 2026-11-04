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
INTERRUPTED = "interrupted: the worker stopped while this attempt was running"
EXHAUSTED_BY_INTERRUPTIONS = (
    "interrupted: the worker stopped while this attempt was running; retries exhausted"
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

    async def pick_next(
        self, now: datetime, *, exclude_types: frozenset[str] = frozenset()
    ) -> Job | None:
        statement = select(Job).where(
            Job.status == JobStatus.QUEUED,
            Job.is_active.is_(True),
            Job.run_at <= now,
            (Job.next_retry_at.is_(None)) | (Job.next_retry_at <= now),
            DEPENDENCIES_COMPLETED,
        )
        if exclude_types:
            statement = statement.where(Job.type.not_in(exclude_types))
        job = await self.session.scalar(
            statement.order_by(Job.run_at, Job.created_at)
            .limit(1)
            .execution_options(populate_existing=True)
        )
        if job is not None:
            job.status = JobStatus.IN_PROGRESS
            await self.session.flush()
        return job

    async def requeue_in_progress(self, max_attempts: int) -> int:
        """Return jobs a dead worker left in_progress, counting that attempt as a failure.

        Without counting it, a job that kills the worker (for example by exhausting its
        memory) would be picked again after every restart, forever.
        """
        interrupted = Job.status == JobStatus.IN_PROGRESS
        exhausted = await self.session.execute(
            update(Job)
            .where(interrupted, Job.retry_count + 1 >= max_attempts)
            .values(
                status=JobStatus.FAILED,
                retry_count=Job.retry_count + 1,
                next_retry_at=None,
                error_message=EXHAUSTED_BY_INTERRUPTIONS,
            )
            .execution_options(synchronize_session="fetch")
        )
        requeued = await self.session.execute(
            update(Job)
            .where(interrupted)
            .values(
                status=JobStatus.QUEUED,
                retry_count=Job.retry_count + 1,
                error_message=INTERRUPTED,
            )
            .execution_options(synchronize_session="fetch")
        )
        await self.session.flush()
        return int(exhausted.rowcount) + int(requeued.rowcount)  # type: ignore[attr-defined]
