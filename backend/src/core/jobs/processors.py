from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.jobs.models import Job


class NextJob(BaseModel):
    type: str
    input_data: dict[str, object] = Field(default_factory=dict)
    run_at: datetime | None = None
    dedupe_key: str | None = None


class ProcessorResult(BaseModel):
    result_data: dict[str, object] = Field(default_factory=dict)
    next_jobs: list[NextJob] = Field(default_factory=list[NextJob])


class BaseProcessor:
    """Stateless job handler.

    Delivery is at-least-once: a job may run again after a partial commit (module services commit
    per use case), so side effects must be idempotent (dedupe keys or natural-key upserts).
    Prefer returning follow-up jobs in ProcessorResult.next_jobs; they are enqueued atomically
    with the completion of this job.
    """

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def process(self, job: Job) -> ProcessorResult:
        raise NotImplementedError


PROCESSOR_MAP: dict[str, type[BaseProcessor]] = {}


def register_processor(job_type: str) -> Callable[[type[BaseProcessor]], type[BaseProcessor]]:
    def decorator(processor_cls: type[BaseProcessor]) -> type[BaseProcessor]:
        PROCESSOR_MAP[job_type] = processor_cls
        return processor_cls

    return decorator
