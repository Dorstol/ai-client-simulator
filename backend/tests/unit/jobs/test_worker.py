from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, update
from src.core.exceptions import NonRetryable
from src.core.jobs.models import Job, JobStatus
from src.core.jobs.processors import BaseProcessor, NextJob, ProcessorResult
from src.core.jobs.repository import JobRepository
from src.core.jobs.service import JobService
from src.core.jobs.worker import Worker

from tests.unit.jobs.conftest import RETRY_INTERVALS, FakeClock, WorkerFactory

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
PAST = NOW - timedelta(hours=1)


async def run_at(worker: Worker, clock: FakeClock, now: datetime) -> bool:
    clock.now = now
    return await worker.run_once(now)


class OkProcessor(BaseProcessor):
    async def process(self, job: Job) -> ProcessorResult:
        return ProcessorResult(result_data={"echo": job.input_data})


class FailingProcessor(BaseProcessor):
    async def process(self, job: Job) -> ProcessorResult:
        raise RuntimeError("boom")


async def test_run_once_returns_false_when_nothing_to_run(make_worker: WorkerFactory) -> None:
    assert await make_worker({"ok": OkProcessor}).run_once(NOW) is False


async def test_run_once_completes_job_and_stores_result(
    job_service: JobService, make_worker: WorkerFactory, clock: FakeClock
) -> None:
    job = await job_service.enqueue("ok", {"a": 1}, run_at=PAST)

    assert await run_at(make_worker({"ok": OkProcessor}), clock, NOW) is True

    assert job.status == JobStatus.COMPLETED
    assert job.result_data == {"echo": {"a": 1}}
    assert job.completed_at == NOW


async def test_completed_at_uses_completion_time_not_pick_time(
    job_service: JobService, make_worker: WorkerFactory, clock: FakeClock
) -> None:
    class Slow(BaseProcessor):
        async def process(self, job: Job) -> ProcessorResult:
            clock.now += timedelta(seconds=100)
            return ProcessorResult()

    job = await job_service.enqueue("slow", {}, run_at=PAST)

    await run_at(make_worker({"slow": Slow}), clock, NOW)

    assert job.completed_at == NOW + timedelta(seconds=100)


async def test_failure_sets_next_retry_at_per_schedule(
    job_service: JobService, make_worker: WorkerFactory, clock: FakeClock
) -> None:
    job = await job_service.enqueue("fail", {}, run_at=PAST)
    worker = make_worker({"fail": FailingProcessor})

    await run_at(worker, clock, NOW)

    assert job.status == JobStatus.QUEUED
    assert job.retry_count == 1
    assert job.next_retry_at == NOW + timedelta(seconds=10)
    assert job.error_message is not None
    assert "boom" in job.error_message

    later = NOW + timedelta(seconds=10)
    await run_at(worker, clock, later)
    assert job.retry_count == 2
    assert job.next_retry_at == later + timedelta(seconds=30)


async def test_backoff_is_measured_from_failure_time_not_pick_time(
    job_service: JobService, make_worker: WorkerFactory, clock: FakeClock
) -> None:
    class SlowFailure(BaseProcessor):
        async def process(self, job: Job) -> ProcessorResult:
            clock.now += timedelta(seconds=100)
            raise RuntimeError("late")

    job = await job_service.enqueue("slow_fail", {}, run_at=PAST)

    await run_at(make_worker({"slow_fail": SlowFailure}), clock, NOW)

    assert job.next_retry_at == NOW + timedelta(seconds=100 + 10)


async def test_failed_job_is_not_rerun_before_next_retry_at(
    job_service: JobService, make_worker: WorkerFactory, clock: FakeClock
) -> None:
    job = await job_service.enqueue("fail", {}, run_at=PAST)
    worker = make_worker({"fail": FailingProcessor})
    await run_at(worker, clock, NOW)

    assert await run_at(worker, clock, NOW + timedelta(seconds=9)) is False
    assert job.retry_count == 1


async def test_exhausted_retries_mark_failed(
    job_service: JobService,
    make_worker: WorkerFactory,
    clock: FakeClock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    job = await job_service.enqueue("fail", {}, run_at=PAST)
    worker = make_worker({"fail": FailingProcessor})
    now = NOW

    for expected_retry_count in (1, 2):
        await run_at(worker, clock, now)
        assert job.retry_count == expected_retry_count
        assert job.status == JobStatus.QUEUED
        now += timedelta(hours=1)
    with caplog.at_level("ERROR"):
        await run_at(worker, clock, now)

    assert job.status == JobStatus.FAILED
    assert job.retry_count == 3
    assert job.error_message is not None
    assert str(job.id) in caplog.text
    assert "fail" in caplog.text
    assert await run_at(worker, clock, now + timedelta(hours=1)) is False


class PermanentFailure(NonRetryable):
    pass


class NonRetryableProcessor(BaseProcessor):
    async def process(self, job: Job) -> ProcessorResult:
        raise PermanentFailure("the model refused")


async def test_non_retryable_error_fails_the_job_at_once(
    job_service: JobService,
    make_worker: WorkerFactory,
    clock: FakeClock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    job = await job_service.enqueue("permanent", {}, run_at=PAST)

    with caplog.at_level("ERROR"):
        await run_at(make_worker({"permanent": NonRetryableProcessor}), clock, NOW)

    assert job.status == JobStatus.FAILED
    assert job.retry_count == 1
    assert job.next_retry_at is None
    assert job.error_message == "PermanentFailure: the model refused"
    assert str(job.id) in caplog.text


async def test_on_exhausted_hook_runs_once_when_a_job_fails_for_good(
    job_service: JobService, make_worker: WorkerFactory, clock: FakeClock
) -> None:
    job = await job_service.enqueue("permanent", {}, run_at=PAST)
    exhausted: list[tuple[str, str]] = []

    async def on_exhausted(failed: Job, error: Exception) -> None:
        exhausted.append((failed.type, str(error)))

    worker = make_worker({"permanent": NonRetryableProcessor}, on_exhausted=on_exhausted)

    await run_at(worker, clock, NOW)

    assert job.status == JobStatus.FAILED
    assert exhausted == [("permanent", "the model refused")]


async def test_on_exhausted_hook_errors_are_logged_not_raised(
    job_service: JobService,
    make_worker: WorkerFactory,
    clock: FakeClock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    job = await job_service.enqueue("permanent", {}, run_at=PAST)

    async def broken_alert(failed: Job, error: Exception) -> None:
        raise RuntimeError("alert channel down")

    worker = make_worker({"permanent": NonRetryableProcessor}, on_exhausted=broken_alert)

    with caplog.at_level("ERROR"):
        await run_at(worker, clock, NOW)

    assert job.status == JobStatus.FAILED
    assert "alert channel down" in caplog.text


async def test_retried_job_does_not_call_the_on_exhausted_hook(
    job_service: JobService, make_worker: WorkerFactory, clock: FakeClock
) -> None:
    await job_service.enqueue("fail", {}, run_at=PAST)
    calls: list[Job] = []

    async def on_exhausted(failed: Job, error: Exception) -> None:
        calls.append(failed)

    worker = make_worker({"fail": FailingProcessor}, on_exhausted=on_exhausted)

    await run_at(worker, clock, NOW)

    assert calls == []


async def test_unknown_job_type_fails_with_clear_message(
    job_service: JobService, make_worker: WorkerFactory
) -> None:
    job = await job_service.enqueue("mystery", {}, run_at=PAST)

    await make_worker({}).run_once(NOW)

    assert job.retry_count == 1
    assert job.status == JobStatus.QUEUED
    assert job.error_message is not None
    assert "Unknown job type: mystery" in job.error_message


async def test_recover_requeues_jobs_stuck_in_progress(
    job_service: JobService, job_repo: JobRepository, make_worker: WorkerFactory
) -> None:
    job = await job_service.enqueue("ok", {}, run_at=PAST)
    assert await job_repo.pick_next(NOW) is not None  # worker died after picking
    worker = make_worker({"ok": OkProcessor})
    assert await worker.run_once(NOW) is False

    assert await worker.recover() == 1

    assert await worker.run_once(NOW) is True
    assert job.status == JobStatus.COMPLETED
    assert job.retry_count == 1


async def test_recover_stops_retrying_a_job_that_kills_the_worker_every_time(
    job_service: JobService, job_repo: JobRepository, make_worker: WorkerFactory
) -> None:
    job = await job_service.enqueue("ok", {}, run_at=PAST)
    worker = make_worker({"ok": OkProcessor})

    for _ in range(len(RETRY_INTERVALS)):
        assert await job_repo.pick_next(NOW) is not None  # the worker dies while running it
        await worker.recover()

    assert job.status == JobStatus.FAILED
    assert job.retry_count == len(RETRY_INTERVALS)
    assert await worker.run_once(NOW) is False


async def test_processor_crash_after_committed_side_effect_does_not_duplicate_when_rerun(
    job_service: JobService, make_worker: WorkerFactory, clock: FakeClock, db_session: object
) -> None:
    crash_once = [True]
    runs: list[str | None] = []

    class SendOnce(BaseProcessor):
        async def process(self, job: Job) -> ProcessorResult:
            runs.append(job.dedupe_key)
            await JobRepository(self.session).enqueue(
                "mail_sent", {}, NOW, f"effect:{job.dedupe_key}", None
            )
            await self.session.commit()
            if crash_once:
                crash_once.pop()
                raise RuntimeError("crashed after committed side effect")
            return ProcessorResult()

    job = await job_service.enqueue("send", {}, run_at=PAST, dedupe_key="mail:1")
    same = await job_service.enqueue("send", {}, run_at=PAST, dedupe_key="mail:1")
    assert same.id == job.id
    worker = make_worker({"send": SendOnce})

    await run_at(worker, clock, NOW)
    assert job.retry_count == 1
    await run_at(worker, clock, NOW + timedelta(seconds=10))

    assert job.status == JobStatus.COMPLETED
    assert runs == ["mail:1", "mail:1"]
    effects = await job_service.session.scalar(
        select(func.count()).select_from(Job).where(Job.type == "mail_sent")
    )
    assert effects == 1


async def test_job_cancelled_while_running_is_not_overwritten(
    job_service: JobService, make_worker: WorkerFactory
) -> None:
    class CancelsItself(BaseProcessor):
        async def process(self, job: Job) -> ProcessorResult:
            await self.session.execute(
                update(Job)
                .where(Job.id == job.id)
                .values(is_active=False, status=JobStatus.CANCELLED)
            )
            return ProcessorResult()

    job = await job_service.enqueue("cancel", {}, run_at=PAST)

    await make_worker({"cancel": CancelsItself}).run_once(NOW)

    await job_service.session.refresh(job)
    assert job.status == JobStatus.CANCELLED


async def test_next_jobs_from_result_are_enqueued_idempotently(
    job_service: JobService, job_repo: JobRepository, make_worker: WorkerFactory
) -> None:
    class Chains(BaseProcessor):
        async def process(self, job: Job) -> ProcessorResult:
            return ProcessorResult(
                next_jobs=[
                    NextJob(type="ok", input_data={}, run_at=NOW, dedupe_key=f"next:{job.id}")
                ]
            )

    await job_service.enqueue("chain", {}, run_at=PAST)
    worker = make_worker({"chain": Chains, "ok": OkProcessor})

    await worker.run_once(NOW)

    nxt = await job_repo.pick_next(NOW)
    assert nxt is not None
    assert nxt.type == "ok"
