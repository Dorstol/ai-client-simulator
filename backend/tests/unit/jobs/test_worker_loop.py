from __future__ import annotations

import asyncio
import uuid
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


async def test_type_limit_keeps_worker_slots_for_other_job_types(
    make_worker: WorkerFactory,
) -> None:
    # Two worker slots; at most one review at a time, so a queued chat reply is not starved by
    # reviews waiting for a browser.
    worker = make_worker({}, type_limits={"review_delivery": 1})
    queue = [
        (uuid.uuid4(), "review_delivery"),
        (uuid.uuid4(), "review_delivery"),
        (uuid.uuid4(), "client_reply"),
    ]
    excluded: list[frozenset[str]] = []
    started: list[str] = []
    release = asyncio.Event()

    async def pick(
        now: datetime, exclude: frozenset[str] = frozenset()
    ) -> tuple[uuid.UUID, str] | None:
        excluded.append(exclude)
        for index, (job_id, job_type) in enumerate(queue):
            if job_type not in exclude:
                del queue[index]
                return job_id, job_type
        return None

    async def execute(job_id: uuid.UUID) -> None:
        started.append(next(t for i, t in picked if i == job_id))
        await release.wait()

    picked = list(queue)

    async def sleep(delay: float) -> None:
        release.set()
        worker.stop()

    worker._pick = pick  # type: ignore[method-assign]  # pyright: ignore[reportPrivateUsage]
    worker._execute = execute  # type: ignore[method-assign]  # pyright: ignore[reportPrivateUsage]
    worker._sleep = sleep  # pyright: ignore[reportPrivateUsage]

    await worker.run_loop()

    assert started == ["review_delivery", "client_reply"]
    assert excluded == [frozenset(), frozenset({"review_delivery"})]
    assert [job_type for _, job_type in queue] == ["review_delivery"]


async def test_type_limit_frees_up_when_the_job_finishes(make_worker: WorkerFactory) -> None:
    worker = make_worker({}, type_limits={"review_delivery": 1})
    queue = [(uuid.uuid4(), "review_delivery"), (uuid.uuid4(), "review_delivery")]
    excluded: list[frozenset[str]] = []

    async def pick(
        now: datetime, exclude: frozenset[str] = frozenset()
    ) -> tuple[uuid.UUID, str] | None:
        excluded.append(exclude)
        if queue and "review_delivery" not in exclude:
            return queue.pop(0)
        return None

    async def execute(job_id: uuid.UUID) -> None:
        return None

    async def sleep(delay: float) -> None:
        await asyncio.sleep(0)
        if not queue:
            worker.stop()

    worker._pick = pick  # type: ignore[method-assign]  # pyright: ignore[reportPrivateUsage]
    worker._execute = execute  # type: ignore[method-assign]  # pyright: ignore[reportPrivateUsage]
    worker._sleep = sleep  # pyright: ignore[reportPrivateUsage]

    await worker.run_loop()

    assert queue == []
    assert frozenset() in excluded[1:]
