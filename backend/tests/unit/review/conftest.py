# pyright: reportUnusedImport=false
from __future__ import annotations

import json
import uuid
from datetime import timedelta
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from src.core.jobs.service import JobService
from src.core.llm import LLMClient
from src.modules.chat.service import ChatService
from src.modules.delivery.checker_runner import CheckerRunner
from src.modules.delivery.schemas import AutoCheckReport, CheckResult
from src.modules.library.models import LibraryOrder
from src.modules.library.service import LibraryService
from src.modules.orders.models import Order, OrderStatus
from src.modules.orders.service import OrderService
from src.modules.review.repository import ReviewRepository
from src.modules.review.review_agent import ReviewAgent
from src.modules.review.service import ReviewService
from src.modules.review.stack_check import RepoInspector

from tests.unit.chat.conftest import (  # noqa: F401
    NOW,
    MakeOrder,
    agent,
    chat_repo,
    chat_service,
    job_service,
    library_service,
    llm,
    make_order,
    make_user,
    order_service,
    profile_service,
    user_id,
)

DEADLINE_AT = NOW + timedelta(days=7)
DELIVERED_AT = NOW + timedelta(days=6)
DELIVERED_URL = "https://delivered.example.com/site"


def review_json(
    communication_score: int = 80,
    strengths: list[str] | None = None,
    gaps: list[str] | None = None,
    review_text: str = "Solid work, ask more questions next time.",
) -> str:
    return json.dumps(
        {
            "communication_score": communication_score,
            "strengths": strengths or ["Clear updates"],
            "gaps": gaps or ["Never asked about the SMS requirement"],
            "review_text": review_text,
        }
    )


def check_report(*, reachable: bool = True, passed: bool = True) -> AutoCheckReport:
    return AutoCheckReport(
        reachable=reachable,
        items=[
            CheckResult(
                id="zx-hero-contrast-check",
                passed=passed,
                evidence="ok" if passed else "unreachable",
            )
        ],
        lighthouse=None,
    )


@pytest.fixture
def review_llm() -> AsyncMock:
    mock = AsyncMock(spec=LLMClient)
    mock.complete.return_value = review_json()
    return mock


@pytest.fixture
def runner() -> AsyncMock:
    mock = AsyncMock(spec=CheckerRunner)
    mock.run.return_value = check_report()
    return mock


@pytest.fixture
def inspector() -> AsyncMock:
    mock = AsyncMock(spec=RepoInspector)
    mock.manifest_text.return_value = None
    return mock


@pytest.fixture
def review_service(
    db_session: AsyncSession,
    order_service: OrderService,  # noqa: F811
    chat_service: ChatService,  # noqa: F811
    library_service: LibraryService,  # noqa: F811
    job_service: JobService,  # noqa: F811
    review_llm: AsyncMock,
    runner: AsyncMock,
    inspector: AsyncMock,
) -> ReviewService:
    return ReviewService(
        db_session,
        ReviewRepository(db_session),
        order_service,
        chat_service,
        library_service,
        job_service,
        runner=runner,
        agent=ReviewAgent(review_llm),
        inspector=inspector,
    )


async def make_delivered_order(
    db_session: AsyncSession,
    make_order: MakeOrder,  # noqa: F811
    *,
    declared_stack: list[str] | None = None,
    repo_url: str | None = None,
    library_stacks: list[str] | None = None,
    owner_id: uuid.UUID | None = None,
) -> Order:
    order = await make_order(OrderStatus.DELIVERED, owner_id=owner_id)
    order.deadline_at = DEADLINE_AT
    order.delivered_at = DELIVERED_AT
    order.delivered_url = DELIVERED_URL
    order.declared_stack = declared_stack or ["html"]
    order.repo_url = repo_url
    if library_stacks is not None:
        library_order = await db_session.get(LibraryOrder, order.library_order_id)
        assert library_order is not None
        library_order.stacks = library_stacks
    await db_session.flush()
    return order
