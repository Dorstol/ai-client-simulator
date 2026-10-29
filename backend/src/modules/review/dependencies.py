from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.chat.dependencies import build_chat_service
from src.modules.delivery.checker_runner import CheckerRunner
from src.modules.review.repository import ReviewRepository
from src.modules.review.review_agent import ReviewAgent
from src.modules.review.service import ReviewService
from src.modules.review.stack_check import RepoInspector


async def build_review_service(
    session: AsyncSession,
    *,
    runner: CheckerRunner | None = None,
    agent: ReviewAgent | None = None,
    inspector: RepoInspector | None = None,
) -> ReviewService:
    """Wire ReviewService outside a request (job processors) through the same DI providers."""
    chat_service = await build_chat_service(session)
    return ReviewService(
        session,
        ReviewRepository(session),
        chat_service.order_service,
        chat_service,
        chat_service.library_service,
        chat_service.job_service,
        runner=runner,
        agent=agent,
        inspector=inspector,
    )
