from __future__ import annotations

from src.core.jobs.models import Job
from src.core.jobs.processors import BaseProcessor, ProcessorResult, register_processor
from src.modules.portfolio.dependencies import build_portfolio_service
from src.modules.portfolio.schemas import PortfolioCaseJobInput
from src.modules.review.service import CREATE_PORTFOLIO_CASE_JOB


@register_processor(CREATE_PORTFOLIO_CASE_JOB)
class CreatePortfolioCaseProcessor(BaseProcessor):
    """Idempotent: the unique order_id makes re-runs return the stored case."""

    async def process(self, job: Job) -> ProcessorResult:
        data = PortfolioCaseJobInput.model_validate(job.input_data)
        service = await build_portfolio_service(self.session)
        case = await service.create_from_review(data.order_id)
        if case is None:
            return ProcessorResult(result_data={"skipped": True})
        return ProcessorResult(result_data={"case_id": str(case.id)})
