from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from src.core.jobs.models import JobStatus
from src.core.jobs.repository import JobRepository
from src.core.jobs.service import JobService

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


async def test_pick_next_skips_future_run_at(
    job_service: JobService, job_repo: JobRepository
) -> None:
    await job_service.enqueue("noop", {}, run_at=NOW + timedelta(seconds=5))

    assert await job_repo.pick_next(NOW) is None
    picked = await job_repo.pick_next(NOW + timedelta(seconds=5))
    assert picked is not None
    assert picked.status == JobStatus.IN_PROGRESS


async def test_pick_next_picks_oldest_first(
    job_service: JobService, job_repo: JobRepository
) -> None:
    first = await job_service.enqueue("noop", {}, run_at=NOW - timedelta(hours=2))
    await job_service.enqueue("noop", {}, run_at=NOW - timedelta(hours=1))

    picked = await job_repo.pick_next(NOW)

    assert picked is not None
    assert picked.id == first.id


async def test_pick_next_skips_future_next_retry_at(
    job_service: JobService, job_repo: JobRepository
) -> None:
    job = await job_service.enqueue("noop", {}, run_at=NOW - timedelta(hours=1))
    job.next_retry_at = NOW + timedelta(seconds=10)
    await job_repo.session.flush()

    assert await job_repo.pick_next(NOW) is None
    assert await job_repo.pick_next(NOW + timedelta(seconds=10)) is not None


async def test_pick_next_waits_for_dependencies(
    job_service: JobService, job_repo: JobRepository
) -> None:
    parent = await job_service.enqueue("noop", {}, run_at=NOW - timedelta(hours=2))
    child = await job_service.enqueue(
        "noop", {}, run_at=NOW - timedelta(hours=1), dependent_on=[parent.id]
    )

    picked_parent = await job_repo.pick_next(NOW)
    assert picked_parent is not None
    assert picked_parent.id == parent.id
    assert await job_repo.pick_next(NOW) is None

    picked_parent.status = JobStatus.COMPLETED
    await job_repo.session.flush()
    picked_child = await job_repo.pick_next(NOW)
    assert picked_child is not None
    assert picked_child.id == child.id


async def test_pick_next_skips_dependency_on_unknown_job(
    job_service: JobService, job_repo: JobRepository
) -> None:
    await job_service.enqueue(
        "noop", {}, run_at=NOW - timedelta(hours=1), dependent_on=[uuid.uuid4()]
    )

    assert await job_repo.pick_next(NOW) is None


async def test_cancelled_job_is_not_picked(
    job_service: JobService, job_repo: JobRepository
) -> None:
    job = await job_service.enqueue("noop", {}, run_at=NOW - timedelta(hours=1))
    job.status = JobStatus.CANCELLED
    await job_repo.session.flush()

    assert await job_repo.pick_next(NOW) is None


async def test_inactive_job_is_not_picked(job_service: JobService, job_repo: JobRepository) -> None:
    job = await job_service.enqueue("noop", {}, run_at=NOW - timedelta(hours=1))
    job.is_active = False
    await job_repo.session.flush()

    assert await job_repo.pick_next(NOW) is None


async def test_enqueue_with_same_dedupe_key_returns_existing_job(job_service: JobService) -> None:
    first = await job_service.enqueue("noop", {"n": 1}, dedupe_key="k1")
    second = await job_service.enqueue("noop", {"n": 2}, dedupe_key="k1")

    assert second.id == first.id
    assert second.input_data == {"n": 1}


async def test_enqueue_without_dedupe_key_inserts_each_time(job_service: JobService) -> None:
    first = await job_service.enqueue("noop", {})
    second = await job_service.enqueue("noop", {})

    assert first.id != second.id


async def test_requeue_in_progress_returns_stuck_jobs_to_queue(
    job_service: JobService, job_repo: JobRepository
) -> None:
    stuck = await job_service.enqueue("noop", {}, run_at=NOW - timedelta(hours=1))
    done = await job_service.enqueue("noop", {}, run_at=NOW - timedelta(hours=1))
    stuck.status = JobStatus.IN_PROGRESS
    done.status = JobStatus.COMPLETED
    await job_repo.session.flush()

    count = await job_repo.requeue_in_progress(max_attempts=3)

    assert count == 1
    await job_repo.session.refresh(stuck)
    await job_repo.session.refresh(done)
    assert stuck.status == JobStatus.QUEUED
    assert done.status == JobStatus.COMPLETED


async def test_requeue_in_progress_counts_the_interrupted_attempt(
    job_service: JobService, job_repo: JobRepository
) -> None:
    stuck = await job_service.enqueue("noop", {}, run_at=NOW - timedelta(hours=1))
    stuck.status = JobStatus.IN_PROGRESS
    stuck.retry_count = 1
    await job_repo.session.flush()

    await job_repo.requeue_in_progress(max_attempts=3)

    await job_repo.session.refresh(stuck)
    assert stuck.status == JobStatus.QUEUED
    assert stuck.retry_count == 2
    assert stuck.error_message is not None
    assert "interrupted" in stuck.error_message


async def test_requeue_in_progress_fails_a_job_that_keeps_killing_the_worker(
    job_service: JobService, job_repo: JobRepository
) -> None:
    poison = await job_service.enqueue("noop", {}, run_at=NOW - timedelta(hours=1))
    other = await job_service.enqueue("noop", {}, run_at=NOW - timedelta(hours=1))
    poison.status = JobStatus.IN_PROGRESS
    poison.retry_count = 2
    poison.next_retry_at = NOW
    other.status = JobStatus.IN_PROGRESS
    await job_repo.session.flush()

    count = await job_repo.requeue_in_progress(max_attempts=3)

    assert count == 2
    await job_repo.session.refresh(poison)
    await job_repo.session.refresh(other)
    assert poison.status == JobStatus.FAILED
    assert poison.retry_count == 3
    assert poison.next_retry_at is None
    assert poison.error_message is not None
    assert "retries exhausted" in poison.error_message
    assert other.status == JobStatus.QUEUED
    assert other.retry_count == 1
    assert await job_repo.pick_next(NOW) is not None
    assert await job_repo.pick_next(NOW) is None


async def test_enqueue_without_commit_is_rolled_back_with_the_caller_transaction(
    job_service: JobService,
) -> None:
    await job_service.enqueue("noop", {}, dedupe_key="tx:1", commit=False)
    await job_service.session.rollback()

    again = await job_service.enqueue("noop", {"n": 2}, dedupe_key="tx:1", commit=False)

    assert again.input_data == {"n": 2}


async def test_pick_next_skips_excluded_types(
    job_service: JobService, job_repo: JobRepository
) -> None:
    await job_service.enqueue("review_delivery", {}, run_at=NOW - timedelta(hours=2))
    chat = await job_service.enqueue("client_reply", {}, run_at=NOW - timedelta(hours=1))

    picked = await job_repo.pick_next(NOW, exclude_types=frozenset({"review_delivery"}))

    assert picked is not None and picked.id == chat.id
    assert await job_repo.pick_next(NOW, exclude_types=frozenset({"review_delivery"})) is None
