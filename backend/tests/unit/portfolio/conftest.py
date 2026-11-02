# pyright: reportUnusedImport=false
# ruff: noqa: F811
from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from src.core.database import get_session
from src.main import app
from src.modules.orders.models import Order, OrderStatus
from src.modules.orders.service import OrderService
from src.modules.portfolio.repository import PortfolioRepository
from src.modules.portfolio.service import PortfolioService
from src.modules.review.service import ReviewService
from src.modules.users.dependencies import require_user
from src.modules.users.models import User
from src.modules.users.repository import UserRepository
from src.modules.users.service import UserService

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
from tests.unit.review.conftest import (  # noqa: F401
    inspector,
    make_delivered_order,
    review_llm,
    review_service,
    runner,
)

REVIEW_AT = NOW + timedelta(days=6, minutes=5)


@pytest.fixture
def portfolio_service(
    db_session: AsyncSession,
    order_service: OrderService,
    review_service: ReviewService,  # noqa: F811
) -> PortfolioService:
    return PortfolioService(
        db_session,
        PortfolioRepository(db_session),
        order_service,
        review_service,
        UserService(db_session, UserRepository(db_session)),
    )


async def reviewed_order(
    db_session: AsyncSession,
    make_order: MakeOrder,
    review_service: ReviewService,  # noqa: F811
    *,
    owner_id: uuid.UUID | None = None,
    slug: str = "bakery-landing",
) -> Order:
    async def make_with_slug(status: OrderStatus, *, owner_id: uuid.UUID | None = None) -> Order:
        return await make_order(status, owner_id=owner_id, slug=slug)

    order = await make_delivered_order(db_session, make_with_slug, owner_id=owner_id)
    await review_service.review(order.id, now=REVIEW_AT)
    assert order.status == OrderStatus.REVIEWED
    return order


@pytest.fixture
async def user(db_session: AsyncSession, user_id: uuid.UUID) -> User:
    found = await db_session.get(User, user_id)
    assert found is not None
    return found


@pytest.fixture
async def client(db_session: AsyncSession, user: User) -> AsyncIterator[AsyncClient]:
    async def override_session() -> AsyncIterator[AsyncSession]:
        yield db_session

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[require_user] = lambda: user
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()
