from __future__ import annotations

from datetime import UTC, datetime

from src.core.jobs.models import Job
from src.core.jobs.processors import BaseProcessor, NextJob, ProcessorResult, register_processor
from src.modules.lifecycle.dependencies import build_lifecycle_service
from src.modules.lifecycle.schemas import LifecycleJobInput
from src.modules.orders.service import (
    CLIENT_CHECK_IN_JOB,
    CLIENT_PATIENCE_JOB,
    ORDER_EXPIRE_JOB,
    REQUIREMENTS_CHANGE_JOB,
)


@register_processor(CLIENT_PATIENCE_JOB)
class ClientPatienceProcessor(BaseProcessor):
    async def process(self, job: Job) -> ProcessorResult:
        data = LifecycleJobInput.model_validate(job.input_data)
        service = await build_lifecycle_service(self.session)
        recheck_at = await service.check_patience(data.order_id, datetime.now(UTC))
        if recheck_at is None:
            return ProcessorResult()
        return ProcessorResult(
            next_jobs=[
                NextJob(
                    type=CLIENT_PATIENCE_JOB,
                    input_data={"order_id": str(data.order_id)},
                    run_at=recheck_at,
                    dedupe_key=f"patience:{data.order_id}:{recheck_at.isoformat()}",
                )
            ]
        )


@register_processor(CLIENT_CHECK_IN_JOB)
class ClientCheckInProcessor(BaseProcessor):
    async def process(self, job: Job) -> ProcessorResult:
        data = LifecycleJobInput.model_validate(job.input_data)
        service = await build_lifecycle_service(self.session)
        await service.post_check_in(data.order_id, datetime.now(UTC))
        return ProcessorResult()


@register_processor(REQUIREMENTS_CHANGE_JOB)
class RequirementsChangeProcessor(BaseProcessor):
    async def process(self, job: Job) -> ProcessorResult:
        data = LifecycleJobInput.model_validate(job.input_data)
        service = await build_lifecycle_service(self.session)
        await service.post_requirements_change(data.order_id, datetime.now(UTC))
        return ProcessorResult()


@register_processor(ORDER_EXPIRE_JOB)
class OrderExpireProcessor(BaseProcessor):
    async def process(self, job: Job) -> ProcessorResult:
        data = LifecycleJobInput.model_validate(job.input_data)
        service = await build_lifecycle_service(self.session)
        await service.expire_if_overdue(data.order_id)
        return ProcessorResult()
