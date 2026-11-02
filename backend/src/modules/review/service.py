from __future__ import annotations

import logging
import uuid
from datetime import datetime

from beartype import beartype
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import settings
from src.core.jobs.service import JobService
from src.core.llm import get_llm_client
from src.modules.chat.service import ChatService
from src.modules.delivery.checker_runner import CheckerRunner
from src.modules.delivery.schemas import AutoCheckReport
from src.modules.delivery.url_guard import UrlGuard
from src.modules.library.schemas import ChecklistItem
from src.modules.library.service import LibraryService
from src.modules.orders.exceptions import InvalidOrderTransition
from src.modules.orders.models import Order, OrderStatus
from src.modules.orders.service import OrderService
from src.modules.review.exceptions import ReviewNotAllowed, ReviewNotFound
from src.modules.review.grading import Grade, GradeInputs, grade
from src.modules.review.models import Review
from src.modules.review.repository import ReviewRepository
from src.modules.review.review_agent import ReviewAgent
from src.modules.review.review_prompt import build_review_input
from src.modules.review.schemas import ReviewOutput
from src.modules.review.stack_check import (
    RepoInspector,
    declared_in_library,
    manifest_contradicts,
)

logger = logging.getLogger(__name__)

CREATE_PORTFOLIO_CASE_JOB = "create_portfolio_case"


def _compact_report(report: AutoCheckReport, *, stack_ok: bool) -> dict[str, object]:
    return {
        "reachable": report.reachable,
        "stack_ok": stack_ok,
        "items": [
            {"id": item.id, "passed": item.passed, "evidence": item.evidence}
            for item in report.items
        ],
        "lighthouse": report.lighthouse.model_dump() if report.lighthouse else None,
    }


@beartype
class ReviewService:
    def __init__(
        self,
        session: AsyncSession,
        repository: ReviewRepository,
        order_service: OrderService,
        chat_service: ChatService,
        library_service: LibraryService,
        job_service: JobService,
        *,
        runner: CheckerRunner | None = None,
        agent: ReviewAgent | None = None,
        inspector: RepoInspector | None = None,
    ) -> None:
        self.session = session
        self.repository = repository
        self.order_service = order_service
        self.chat_service = chat_service
        self.library_service = library_service
        self.job_service = job_service
        self._runner = runner
        self._agent = agent
        self._inspector = inspector

    @property
    def runner(self) -> CheckerRunner:
        if self._runner is None:
            self._runner = CheckerRunner(UrlGuard())
        return self._runner

    @property
    def agent(self) -> ReviewAgent:
        if self._agent is None:
            self._agent = ReviewAgent(get_llm_client())
        return self._agent

    @property
    def inspector(self) -> RepoInspector:
        if self._inspector is None:
            self._inspector = RepoInspector()
        return self._inspector

    async def get_for_user(self, order_id: uuid.UUID, user_id: uuid.UUID) -> Review:
        await self.order_service.get(order_id, user_id)
        review = await self.repository.get_by_order(order_id)
        if review is None:
            raise ReviewNotFound()
        return review

    async def get_by_order(self, order_id: uuid.UUID) -> Review | None:
        return await self.repository.get_by_order(order_id)

    async def review(self, order_id: uuid.UUID, *, now: datetime) -> Review:
        """Review a delivered order; idempotent, so a re-run returns the stored review."""
        existing = await self.repository.get_by_order(order_id)
        if existing is not None:
            return existing
        order = await self.order_service.get_by_id(order_id)
        if (
            order.status != OrderStatus.DELIVERED
            or order.delivered_url is None
            or order.delivered_at is None
            or order.deadline_at is None
        ):
            raise ReviewNotAllowed()
        library_order = await self.library_service.get(order.library_order_id)
        messages = await self.chat_service.transcript(order_id)
        checklist = [ChecklistItem.model_validate(item) for item in library_order.checklist]
        declared = list(order.declared_stack or [])
        # Reads only: end the transaction so no connection idles in transaction during the slow
        # browser check, repo fetch and LLM call (sessions keep loaded objects after commit).
        await self.session.commit()

        stack_ok = declared_in_library(declared, library_order.stacks)
        if stack_ok and order.repo_url:
            manifest = await self.inspector.manifest_text(order.repo_url)
            stack_ok = not manifest_contradicts(library_order.stacks, manifest)
        report = await self.runner.run(order.delivered_url, checklist)
        output = await self.agent.review(
            build_review_input(
                order, library_order.gotchas, messages, report, checklist, stack_ok=stack_ok
            )
        )
        result = grade(
            GradeInputs(
                checklist_results=report.items,
                delivered_at=order.delivered_at,
                deadline_at=order.deadline_at,
                stack_ok=stack_ok,
                communication_score=output.communication_score,
            ),
            late_grace_hours=settings.late_grace_hours,
        )
        return await self._store(order, result, output, report, stack_ok, now)

    async def _store(
        self,
        order: Order,
        result: Grade,
        output: ReviewOutput,
        report: AutoCheckReport,
        stack_ok: bool,
        now: datetime,
    ) -> Review:
        # Plain value: a rollback below expires the order instance.
        order_id = order.id
        review = await self.repository.insert_if_absent(
            order_id=order_id,
            total=result.total,
            checklist=result.checklist,
            communication=result.communication,
            deadline=result.deadline,
            fail_reason=result.fail_reason,
            strengths=output.strengths,
            gaps=output.gaps,
            review_text=output.review_text,
            report=_compact_report(report, stack_ok=stack_ok),
            reviewed_at=now,
        )
        if review is None:
            return await self._stored(order_id)
        target = OrderStatus.FAILED if result.fail_reason else OrderStatus.REVIEWED
        if target == OrderStatus.REVIEWED:
            await self.job_service.enqueue(
                CREATE_PORTFOLIO_CASE_JOB,
                {"order_id": str(order_id)},
                run_at=now,
                dedupe_key=f"portfolio:{order_id}",
                commit=False,
            )
        try:
            # One commit stores the review, the portfolio job and the new status together.
            await self.order_service.transition(
                order_id,
                target,
                fail_reason=result.fail_reason,
                expected_from={OrderStatus.DELIVERED},
            )
        except InvalidOrderTransition:
            await self.session.rollback()
            logger.warning("Review dropped, order is no longer delivered order_id=%s", order_id)
            return await self._stored(order_id)
        return review

    async def _stored(self, order_id: uuid.UUID) -> Review:
        existing = await self.repository.get_by_order(order_id)
        if existing is None:
            raise ReviewNotAllowed()
        return existing
