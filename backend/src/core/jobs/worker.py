from __future__ import annotations

import asyncio
import functools
import logging
import signal
import uuid
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping
from contextlib import AbstractAsyncContextManager
from datetime import UTC, datetime, timedelta

from beartype import beartype
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import settings
from src.core.exceptions import NonRetryable
from src.core.jobs.models import Job, JobStatus
from src.core.jobs.processors import PROCESSOR_MAP, BaseProcessor
from src.core.jobs.repository import JobRepository

logger = logging.getLogger(__name__)

SessionFactory = Callable[[], AbstractAsyncContextManager[AsyncSession]]
Clock = Callable[[], datetime]
Sleep = Callable[[float], Awaitable[None]]
# Runs after a job is marked failed for good (retries exhausted or a NonRetryable error), for
# example to alert ops; its own errors are logged and never affect the worker.
ExhaustedHook = Callable[[Job, Exception], Awaitable[None]]


def utc_now() -> datetime:
    return datetime.now(UTC)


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
        error_backoff: float = 5.0,
        clock: Clock = utc_now,
        sleep: Sleep | None = None,
        on_exhausted: ExhaustedHook | None = None,
        type_limits: Mapping[str, int] | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.processors = processors
        self.retry_intervals = (
            settings.retry_intervals if retry_intervals is None else retry_intervals
        )
        self.max_concurrent = max_concurrent
        self.poll_interval = poll_interval
        self.error_backoff = error_backoff
        self.clock = clock
        self.on_exhausted = on_exhausted
        # Most jobs of one type that run at once, so slow jobs (a review waits for one of the
        # few browser slots) cannot take every worker slot from quick ones such as chat replies.
        self.type_limits: Mapping[str, int] = type_limits or {}
        self._sleep: Sleep = sleep or self._wait_or_stop
        self._stopping = asyncio.Event()

    def stop(self) -> None:
        self._stopping.set()

    async def recover(self) -> int:
        async with self.session_factory() as session:
            count = await JobRepository(session).requeue_in_progress(
                max_attempts=len(self.retry_intervals)
            )
            await session.commit()
        if count:
            logger.warning("Requeued jobs left in_progress by a previous worker count=%d", count)
        return count

    async def run_once(self, now: datetime) -> bool:
        picked = await self._pick(now)
        if picked is None:
            return False
        await self._execute(picked[0])
        return True

    async def run_forever(self) -> None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, self.stop)
        await self.recover()
        await self.run_loop()

    async def run_loop(self) -> None:
        running: set[asyncio.Task[None]] = set()
        running_types: Counter[str] = Counter()
        while not self._stopping.is_set():
            if len(running) < self.max_concurrent:
                full = frozenset(
                    job_type
                    for job_type, limit in self.type_limits.items()
                    if running_types[job_type] >= limit
                )
                try:
                    picked = await self._pick(self.clock(), full)
                except Exception:
                    logger.exception("Picking the next job failed; backing off")
                    await self._sleep(self.error_backoff)
                    continue
                if picked is not None:
                    job_id, job_type = picked
                    running_types[job_type] += 1
                    task = asyncio.create_task(self._execute(job_id))
                    running.add(task)
                    task.add_done_callback(
                        functools.partial(self._task_done, running, running_types, job_type)
                    )
                    continue
            await self._sleep(self.poll_interval)
        if running:
            await asyncio.gather(*running, return_exceptions=True)

    def _task_done(
        self,
        running: set[asyncio.Task[None]],
        running_types: Counter[str],
        job_type: str,
        task: asyncio.Task[None],
    ) -> None:
        running.discard(task)
        running_types[job_type] -= 1
        if not task.cancelled() and task.exception() is not None:
            logger.error("Job task crashed", exc_info=task.exception())

    async def _wait_or_stop(self, delay: float) -> None:
        try:
            await asyncio.wait_for(self._stopping.wait(), timeout=delay)
        except TimeoutError:
            pass

    async def _pick(
        self, now: datetime, exclude: frozenset[str] = frozenset()
    ) -> tuple[uuid.UUID, str] | None:
        async with self.session_factory() as session:
            job = await JobRepository(session).pick_next(now, exclude_types=exclude)
            if job is None:
                return None
            picked = (job.id, job.type)
            await session.commit()
            return picked

    async def _execute(self, job_id: uuid.UUID) -> None:
        try:
            await self._run_job(job_id)
        except Exception:
            logger.exception(
                "Job execution crashed job_id=%s; it stays in_progress until the next worker start",
                job_id,
            )

    async def _run_job(self, job_id: uuid.UUID) -> None:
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
                repository = JobRepository(session)
                for next_job in result.next_jobs:
                    await repository.enqueue(
                        next_job.type,
                        next_job.input_data,
                        next_job.run_at or self.clock(),
                        next_job.dedupe_key,
                        None,
                    )
                job.status = JobStatus.COMPLETED
                job.result_data = result.result_data
                job.error_message = None
                job.completed_at = self.clock()
                await session.commit()
            except Exception as error:
                await session.rollback()
                await self._record_failure(session, job_id, error)

    async def _record_failure(
        self, session: AsyncSession, job_id: uuid.UUID, error: Exception
    ) -> None:
        job = await session.get(Job, job_id, populate_existing=True)
        if job is None or not job.is_active or job.status != JobStatus.IN_PROGRESS:
            await session.commit()
            return
        failed_at = self.clock()
        job.retry_count += 1
        job.error_message = f"{type(error).__name__}: {error}"
        if not isinstance(error, NonRetryable) and job.retry_count < len(self.retry_intervals):
            job.status = JobStatus.QUEUED
            job.next_retry_at = failed_at + timedelta(
                seconds=self.retry_intervals[job.retry_count - 1]
            )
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
                "Job failed, retries exhausted job_id=%s type=%s retryable=%s error=%s",
                job.id,
                job.type,
                not isinstance(error, NonRetryable),
                job.error_message,
            )
        await session.commit()
        if job.status == JobStatus.FAILED and self.on_exhausted is not None:
            try:
                await self.on_exhausted(job, error)
            except Exception:
                logger.exception("The on_exhausted hook failed job_id=%s", job.id)
