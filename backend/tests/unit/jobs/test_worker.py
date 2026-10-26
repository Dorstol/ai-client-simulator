from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import update
from src.core.jobs.models import Job, JobStatus
from src.core.jobs.processors import BaseProcessor, NextJob, ProcessorResult
from src.core.jobs.repository import JobRepository
from src.core.jobs.service import JobService
from src.core.jobs.worker import Worker

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
PAST = NOW - timedelta(hours=1)
MakeWorker = Callable[[Mapping[str, type[BaseProcessor]]], Worker]


class OkProcessor(BaseProcessor):
    async def process(self, job: Job) -> ProcessorResult:
        return ProcessorResult(result_data={"echo": job.input_data})


class FailingProcessor(BaseProcessor):
    async def process(self, job: Job) -> ProcessorResult:
        raise RuntimeError("boom")


async def test_run_once_returns_false_when_nothing_to_run(make_worker: MakeWorker) -> None:
    assert await make_worker({"ok": OkProcessor}).run_once(NOW) is False


async def test_run_once_completes_job_and_stores_result(
    job_service: JobService, make_worker: MakeWorker
) -> None:
    job = await job_service.enqueue("ok", {"a": 1}, run_at=PAST)

    assert await make_worker({"ok": OkProcessor}).run_once(NOW) is True

    assert job.status == JobStatus.COMPLETED
    assert job.result_data == {"echo": {"a": 1}}
    assert job.completed_at == NOW


async def test_failure_sets_next_retry_at_per_schedule(
    job_service: JobService, make_worker: MakeWorker
) -> None:
    job = await job_service.enqueue("fail", {}, run_at=PAST)
    worker = make_worker({"fail": FailingProcessor})

    await worker.run_once(NOW)

    assert job.status == JobStatus.QUEUED
    assert job.retry_count == 1
    assert job.next_retry_at == NOW + timedelta(seconds=10)
    assert job.error_message is not None
    assert "boom" in job.error_message

    later = NOW + timedelta(seconds=10)
    await worker.run_once(later)
    assert job.retry_count == 2
    assert job.next_retry_at == later + timedelta(seconds=30)


async def test_failed_job_is_not_rerun_before_next_retry_at(
    job_service: JobService, make_worker: MakeWorker
) -> None:
    job = await job_service.enqueue("fail", {}, run_at=PAST)
    worker = make_worker({"fail": FailingProcessor})
    await worker.run_once(NOW)

    assert await worker.run_once(NOW + timedelta(seconds=9)) is False
    assert job.retry_count == 1


async def test_exhausted_retries_mark_failed(
    job_service: JobService, make_worker: MakeWorker, caplog: pytest.LogCaptureFixture
) -> None:
    job = await job_service.enqueue("fail", {}, run_at=PAST)
    worker = make_worker({"fail": FailingProcessor})
    now = NOW

    for _ in range(3):
        await worker.run_once(now)
        assert job.status == JobStatus.QUEUED
        now += timedelta(hours=1)
    with caplog.at_level("ERROR"):
        await worker.run_once(now)

    assert job.status == JobStatus.FAILED
    assert job.retry_count == 4
    assert job.error_message is not None
    assert str(job.id) in caplog.text
    assert "fail" in caplog.text
    assert await worker.run_once(now + timedelta(hours=1)) is False


async def test_unknown_job_type_fails_with_clear_message(
    job_service: JobService, make_worker: MakeWorker
) -> None:
    job = await job_service.enqueue("mystery", {}, run_at=PAST)

    await make_worker({}).run_once(NOW)

    assert job.retry_count == 1
    assert job.status == JobStatus.QUEUED
    assert job.error_message is not None
    assert "Unknown job type: mystery" in job.error_message


async def test_recover_requeues_jobs_stuck_in_progress(
    job_service: JobService, job_repo: JobRepository, make_worker: MakeWorker
) -> None:
    job = await job_service.enqueue("ok", {}, run_at=PAST)
    assert await job_repo.pick_next(NOW) is not None  # worker died after picking
    worker = make_worker({"ok": OkProcessor})
    assert await worker.run_once(NOW) is False

    assert await worker.recover() == 1

    assert await worker.run_once(NOW) is True
    assert job.status == JobStatus.COMPLETED


async def test_processor_crash_after_side_effect_does_not_duplicate_when_rerun(
    job_service: JobService, make_worker: MakeWorker
) -> None:
    effects: dict[str, int] = {}
    crash_once = [True]

    class SendOnce(BaseProcessor):
        async def process(self, job: Job) -> ProcessorResult:
            key = job.dedupe_key or ""
            if key not in effects:
                effects[key] = 1
                if crash_once.pop():
                    raise RuntimeError("crashed after side effect")
            return ProcessorResult()

    first = await job_service.enqueue("send", {}, run_at=PAST, dedupe_key="mail:1")
    again = await job_service.enqueue("send", {}, run_at=PAST, dedupe_key="mail:1")
    assert again.id == first.id
    worker = make_worker({"send": SendOnce})

    await worker.run_once(NOW)
    assert first.retry_count == 1
    await worker.run_once(NOW + timedelta(seconds=10))

    assert first.status == JobStatus.COMPLETED
    assert effects == {"mail:1": 1}


async def test_job_cancelled_while_running_is_not_overwritten(
    job_service: JobService, make_worker: MakeWorker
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
    job_service: JobService, job_repo: JobRepository, make_worker: MakeWorker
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
