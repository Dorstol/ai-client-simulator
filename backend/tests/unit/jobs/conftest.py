from __future__ import annotations

from collections.abc import AsyncGenerator, Callable, Mapping
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import UTC, datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from src.core.jobs.processors import BaseProcessor
from src.core.jobs.repository import JobRepository
from src.core.jobs.service import JobService
from src.core.jobs.worker import ExhaustedHook, Sleep, Worker

RETRY_INTERVALS = [10, 30, 60]
START = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


class FakeClock:
    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> datetime:
        return self.now


class WorkerFactory:
    def __init__(self, db_session: AsyncSession, clock: FakeClock) -> None:
        self.db_session = db_session
        self.clock = clock

    def session_factory(self) -> AbstractAsyncContextManager[AsyncSession]:
        @asynccontextmanager
        async def factory() -> AsyncGenerator[AsyncSession]:
            yield self.db_session

        return factory()

    def __call__(
        self,
        processors: Mapping[str, type[BaseProcessor]],
        *,
        session_factory: Callable[[], AbstractAsyncContextManager[AsyncSession]] | None = None,
        sleep: Sleep | None = None,
        on_exhausted: ExhaustedHook | None = None,
        type_limits: Mapping[str, int] | None = None,
    ) -> Worker:
        return Worker(
            session_factory or self.session_factory,
            processors=processors,
            retry_intervals=RETRY_INTERVALS,
            max_concurrent=2,
            poll_interval=0.5,
            error_backoff=7.0,
            clock=self.clock,
            sleep=sleep,
            on_exhausted=on_exhausted,
            type_limits=type_limits,
        )


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def job_repo(db_session: AsyncSession) -> JobRepository:
    return JobRepository(db_session)


@pytest.fixture
def job_service(db_session: AsyncSession, job_repo: JobRepository) -> JobService:
    return JobService(db_session, job_repo)


@pytest.fixture
def make_worker(db_session: AsyncSession, clock: FakeClock) -> WorkerFactory:
    return WorkerFactory(db_session, clock)
