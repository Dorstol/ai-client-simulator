from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from src.core.database import get_session
from src.main import app, render_llms_txt
from src.modules.review.service import ReviewService
from src.modules.users.dependencies import require_user
from src.modules.users.models import User

from tests.unit.chat.conftest import NOW, MakeOrder, MakeUser
from tests.unit.review.conftest import make_delivered_order

REVIEW_AT = NOW + timedelta(days=6, minutes=5)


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


def review_url(order_id: uuid.UUID) -> str:
    return f"/api/v1/orders/{order_id}/review"


async def test_owner_gets_review_without_report(
    client: AsyncClient,
    review_service: ReviewService,
    db_session: AsyncSession,
    make_order: MakeOrder,
) -> None:
    order = await make_delivered_order(db_session, make_order)
    review = await review_service.review(order.id, now=REVIEW_AT)

    response = await client.get(review_url(order.id))

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == str(review.id)
    assert body["total"] == review.total
    assert body["review_text"] == review.review_text
    assert "report" not in body
    assert "zx-hero-contrast-check" not in response.text


async def test_order_without_review_is_404(client: AsyncClient, make_order: MakeOrder) -> None:
    order = await make_order()

    response = await client.get(review_url(order.id))

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "REVIEW_NOT_FOUND"


async def test_foreign_order_review_is_404(
    client: AsyncClient,
    review_service: ReviewService,
    db_session: AsyncSession,
    make_order: MakeOrder,
    make_user: MakeUser,
) -> None:
    stranger = await make_user("stranger@example.com")
    foreign = await make_delivered_order(db_session, make_order, owner_id=stranger)
    await review_service.review(foreign.id, now=REVIEW_AT)

    response = await client.get(review_url(foreign.id))

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "ORDER_NOT_FOUND"


async def test_unauthenticated_request_is_401(
    db_session: AsyncSession, make_order: MakeOrder
) -> None:
    async def override_session() -> AsyncIterator[AsyncSession]:
        yield db_session

    order = await make_order()
    app.dependency_overrides[get_session] = override_session
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
            response = await c.get(review_url(order.id))
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 401


def test_llms_txt_lists_the_review_route() -> None:
    assert "GET /api/v1/orders/{order_id}/review" in render_llms_txt(app)
