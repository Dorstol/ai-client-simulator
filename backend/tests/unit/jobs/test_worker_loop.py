from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from src.core.jobs.service import JobService

from tests.unit.jobs.conftest import WorkerFactory

PAST = datetime(2026, 1, 1, 11, 0, tzinfo=UTC)


class FlakyFactory:
    def __init__(self, session: AsyncSession, fail_calls: set[int]) -> None:
        self.session = session
        self.fail_calls = fail_calls
        self.calls = 0

    def __call__(self) -> AbstractAsyncContextManager[AsyncSession]:
        self.calls += 1
        call = self.calls
        session = self.session
        fail = call in self.fail_calls

        @asynccontextmanager
        async def factory() -> AsyncGenerator[AsyncSession]:
            if fail:
                raise ConnectionError(f"db down on call {call}")
            yield session

        return factory()


async def test_loop_survives_pick_error_logs_and_backs_off(
    db_session: AsyncSession, make_worker: WorkerFactory, caplog: pytest.LogCaptureFixture
) -> None:
    delays: list[float] = []

    async def sleep(delay: float) -> None:
        delays.append(delay)
        if len(delays) == 2:
            worker.stop()

    worker = make_worker({}, session_factory=FlakyFactory(db_session, {1}), sleep=sleep)

    with caplog.at_level("ERROR"):
        await worker.run_loop()

    assert delays == [7.0, 0.5]
    assert "Picking the next job failed" in caplog.text
    assert "db down on call 1" in caplog.text


async def test_execute_crash_before_try_is_logged_not_raised(
    db_session: AsyncSession,
    job_service: JobService,
    make_worker: WorkerFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    job_id = (await job_service.enqueue("ok", {}, run_at=PAST)).id
    worker = make_worker({}, session_factory=FlakyFactory(db_session, {1}))

    with caplog.at_level("ERROR"):
        await worker._execute(job_id)  # pyright: ignore[reportPrivateUsage]

    assert f"job_id={job_id}" in caplog.text
    assert "db down on call 1" in caplog.text


async def test_failure_while_recording_failure_is_logged_not_raised(
    job_service: JobService, make_worker: WorkerFactory, caplog: pytest.LogCaptureFixture
) -> None:
    job_id = (await job_service.enqueue("mystery", {}, run_at=PAST)).id
    worker = make_worker({})

    async def broken(*args: object, **kwargs: object) -> None:
        raise ConnectionError("commit failed")

    worker._record_failure = broken  # type: ignore[method-assign]  # pyright: ignore[reportPrivateUsage]
    with caplog.at_level("ERROR"):
        assert await worker.run_once(PAST + timedelta(hours=2)) is True

    assert f"job_id={job_id}" in caplog.text
    assert "commit failed" in caplog.text
