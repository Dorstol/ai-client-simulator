from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from src.core.database import get_session
from src.main import app, create_app
from src.modules.users.dependencies import require_user
from src.modules.users.models import User

from tests.unit.orders.conftest import MakeLibraryOrder


@pytest.fixture
async def user(db_session: AsyncSession, user_id: uuid.UUID) -> User:
    found = await db_session.get(User, user_id)
    assert found is not None
    return found


def wire(application: FastAPI, db_session: AsyncSession, user: User | None) -> None:
    async def override_session() -> AsyncIterator[AsyncSession]:
        yield db_session

    application.dependency_overrides[get_session] = override_session
    if user is not None:
        application.dependency_overrides[require_user] = lambda: user


@pytest.fixture
async def client(db_session: AsyncSession, user: User) -> AsyncIterator[AsyncClient]:
    wire(app, db_session, user)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
async def dev_client(db_session: AsyncSession, user: User) -> AsyncIterator[AsyncClient]:
    dev_app = create_app("dev")
    wire(dev_app, db_session, user)
    async with AsyncClient(transport=ASGITransport(app=dev_app), base_url="http://test") as c:
        yield c


async def test_subscription_requires_auth(db_session: AsyncSession) -> None:
    anonymous = create_app("prod")
    wire(anonymous, db_session, None)
    async with AsyncClient(transport=ASGITransport(app=anonymous), base_url="http://test") as c:
        response = await c.get("/api/v1/subscription")

    assert response.status_code == 401


async def test_subscription_shape_for_free_user(
    client: AsyncClient, make_library_order: MakeLibraryOrder
) -> None:
    entry = await make_library_order()
    await client.post("/api/v1/orders", json={"library_order_id": str(entry.id)})

    response = await client.get("/api/v1/subscription")

    assert response.status_code == 200
    assert response.json() == {
        "plan": "free",
        "effective_plan": "free",
        "limit": 3,
        "used": 1,
        "current_period_end": None,
    }


async def test_apply_over_quota_is_403_with_limit_and_used(
    client: AsyncClient,
    make_library_order: MakeLibraryOrder,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("src.core.config.settings.max_parallel_orders", 50)
    for index in range(3):
        entry = await make_library_order(f"slot-{index}")
        assert (
            await client.post("/api/v1/orders", json={"library_order_id": str(entry.id)})
        ).status_code == 201
    entry = await make_library_order("over")

    response = await client.post("/api/v1/orders", json={"library_order_id": str(entry.id)})

    assert response.status_code == 403
    detail = response.json()["detail"]
    assert detail["code"] == "QUOTA_EXCEEDED"
    assert "3" in detail["message"]


async def test_dev_upgrade_makes_user_pro(dev_client: AsyncClient) -> None:
    response = await dev_client.post("/api/v1/billing/dev-upgrade")

    assert response.status_code == 200
    body = (await dev_client.get("/api/v1/subscription")).json()
    assert (body["plan"], body["effective_plan"], body["limit"]) == ("pro", "pro", 20)
    assert datetime.fromisoformat(body["current_period_end"]) > datetime.now(UTC)


@pytest.mark.parametrize("env", ["prod", "staging", ""])
async def test_dev_upgrade_route_absent_outside_dev(
    db_session: AsyncSession, user: User, env: str
) -> None:
    other = create_app(env)
    wire(other, db_session, user)
    async with AsyncClient(transport=ASGITransport(app=other), base_url="http://test") as c:
        response = await c.post("/api/v1/billing/dev-upgrade")
    paths = other.openapi()["paths"]

    assert response.status_code == 404
    assert "/api/v1/billing/dev-upgrade" not in paths
    assert "/api/v1/subscription" in paths
