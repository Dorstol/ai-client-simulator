from __future__ import annotations

import asyncio
import logging
import signal
import uuid
from collections.abc import Callable, Mapping
from contextlib import AbstractAsyncContextManager
from datetime import UTC, datetime, timedelta

from beartype import beartype
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import settings
from src.core.jobs.models import Job, JobStatus
from src.core.jobs.processors import PROCESSOR_MAP, BaseProcessor
from src.core.jobs.repository import JobRepository
from src.core.jobs.service import JobService

logger = logging.getLogger(__name__)

SessionFactory = Callable[[], AbstractAsyncContextManager[AsyncSession]]


class UnknownJobType(Exception):
    pass


@beartype
class Worker:
    def __init__(
        self,
        session_factory: SessionFactory,
        *,
        processors: Mapping[str, type[BaseProcessor]] = PROCESSOR_MAP,
        retry_intervals: list[int] | None = None,
        max_concurrent: int = settings.max_concurrent_jobs,
        poll_interval: float = settings.job_processor_poll_interval,
    ) -> None:
        self.session_factory = session_factory
        self.processors = processors
        self.retry_intervals = (
            settings.retry_intervals if retry_intervals is None else retry_intervals
        )
        self.max_concurrent = max_concurrent
        self.poll_interval = poll_interval
        self._stopping = asyncio.Event()

    def stop(self) -> None:
        self._stopping.set()

    async def recover(self) -> int:
        async with self.session_factory() as session:
            count = await JobRepository(session).requeue_in_progress()
            await session.commit()
        if count:
            logger.warning("Requeued jobs left in_progress by a previous worker count=%d", count)
        return count

    async def run_once(self, now: datetime) -> bool:
        job_id = await self._pick(now)
        if job_id is None:
            return False
        await self._execute(job_id, now)
        return True

    async def run_forever(self) -> None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, self.stop)
        await self.recover()
        running: set[asyncio.Task[None]] = set()
        while not self._stopping.is_set():
            now = datetime.now(UTC)
            picked = False
            if len(running) < self.max_concurrent:
                job_id = await self._pick(now)
                if job_id is not None:
                    picked = True
                    task = asyncio.create_task(self._execute(job_id, now))
                    running.add(task)
                    task.add_done_callback(running.discard)
            if not picked:
                try:
                    await asyncio.wait_for(self._stopping.wait(), timeout=self.poll_interval)
                except TimeoutError:
                    pass
        if running:
            await asyncio.gather(*running)

    async def _pick(self, now: datetime) -> uuid.UUID | None:
        async with self.session_factory() as session:
            job = await JobRepository(session).pick_next(now)
            if job is None:
                return None
            job_id = job.id
            await session.commit()
            return job_id

    async def _execute(self, job_id: uuid.UUID, now: datetime) -> None:
        async with self.session_factory() as session:
            job = await session.get(Job, job_id, populate_existing=True)
            if job is None:
                return
            try:
                processor_cls = self.processors.get(job.type)
                if processor_cls is None:
                    raise UnknownJobType(f"Unknown job type: {job.type}")
                result = await processor_cls(session).process(job)
                await session.refresh(job)
                if not job.is_active or job.status != JobStatus.IN_PROGRESS:
                    await session.commit()
                    return
                service = JobService(session, JobRepository(session))
                for next_job in result.next_jobs:
                    await service.repository.enqueue(
                        next_job.type,
                        next_job.input_data,
                        next_job.run_at or now,
                        next_job.dedupe_key,
                        None,
                    )
                job.status = JobStatus.COMPLETED
                job.result_data = result.result_data
                job.error_message = None
                job.completed_at = now
                await session.commit()
            except Exception as error:
                await session.rollback()
                await self._record_failure(session, job_id, error, now)

    async def _record_failure(
        self, session: AsyncSession, job_id: uuid.UUID, error: Exception, now: datetime
    ) -> None:
        job = await session.get(Job, job_id, populate_existing=True)
        if job is None or not job.is_active or job.status != JobStatus.IN_PROGRESS:
            await session.commit()
            return
        job.retry_count += 1
        job.error_message = f"{type(error).__name__}: {error}"
        if job.retry_count <= len(self.retry_intervals):
            job.status = JobStatus.QUEUED
            job.next_retry_at = now + timedelta(seconds=self.retry_intervals[job.retry_count - 1])
            logger.warning(
                "Job failed, will retry job_id=%s type=%s retry_count=%d error=%s",
                job.id,
                job.type,
                job.retry_count,
                job.error_message,
            )
        else:
            job.status = JobStatus.FAILED
            job.next_retry_at = None
            logger.error(
                "Job failed, retries exhausted job_id=%s type=%s error=%s",
                job.id,
                job.type,
                job.error_message,
            )
        await session.commit()
