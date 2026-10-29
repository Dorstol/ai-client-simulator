from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from src.core.jobs.models import Job
from src.core.jobs.processors import BaseProcessor, ProcessorResult, register_processor
from src.modules.delivery.checker_runner import CheckerRunner
from src.modules.delivery.service import REVIEW_DELIVERY_JOB
from src.modules.review.dependencies import build_review_service
from src.modules.review.exceptions import ReviewNotAllowed
from src.modules.review.review_agent import ReviewAgent
from src.modules.review.schemas import ReviewJobInput
from src.modules.review.stack_check import RepoInspector


@register_processor(REVIEW_DELIVERY_JOB)
class ReviewDeliveryProcessor(BaseProcessor):
    """Idempotent: the unique order_id makes re-runs return the stored review.

    A malformed model reply raises ReviewOutputInvalid, so the job fails and retries with backoff.
    """

    def __init__(
        self,
        session: AsyncSession,
        runner: CheckerRunner | None = None,
        agent: ReviewAgent | None = None,
        inspector: RepoInspector | None = None,
    ) -> None:
        super().__init__(session)
        self.runner = runner
        self.agent = agent
        self.inspector = inspector

    async def process(self, job: Job) -> ProcessorResult:
        data = ReviewJobInput.model_validate(job.input_data)
        service = await build_review_service(
            self.session, runner=self.runner, agent=self.agent, inspector=self.inspector
        )
        try:
            review = await service.review(data.order_id, now=datetime.now(UTC))
        except ReviewNotAllowed:
            return ProcessorResult(result_data={"skipped": True})
        return ProcessorResult(result_data={"review_id": str(review.id), "total": review.total})
