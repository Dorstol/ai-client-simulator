from __future__ import annotations

from collections.abc import AsyncGenerator, Callable, Mapping
from contextlib import asynccontextmanager

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from src.core.jobs.processors import BaseProcessor
from src.core.jobs.repository import JobRepository
from src.core.jobs.service import JobService
from src.core.jobs.worker import Worker

RETRY_INTERVALS = [10, 30, 60]


@pytest.fixture
def job_repo(db_session: AsyncSession) -> JobRepository:
    return JobRepository(db_session)


@pytest.fixture
def job_service(db_session: AsyncSession, job_repo: JobRepository) -> JobService:
    return JobService(db_session, job_repo)


@pytest.fixture
def make_worker(
    db_session: AsyncSession,
) -> Callable[[Mapping[str, type[BaseProcessor]]], Worker]:
    @asynccontextmanager
    async def session_factory() -> AsyncGenerator[AsyncSession]:
        yield db_session

    def _make(processors: Mapping[str, type[BaseProcessor]]) -> Worker:
        return Worker(
            session_factory,
            processors=processors,
            retry_intervals=RETRY_INTERVALS,
            max_concurrent=2,
            poll_interval=0.0,
        )

    return _make
