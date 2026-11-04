from __future__ import annotations

import uuid
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from src.core.database import get_session
from src.main import app
from src.modules.delivery.dependencies import get_url_guard
from src.modules.delivery.url_guard import UrlGuard
from src.modules.orders.models import OrderStatus
from src.modules.users.dependencies import require_user
from src.modules.users.models import User

from tests.unit.delivery.conftest import SITE_URL, MakeOrder, MakeUser

PAYLOAD = {
    "url": SITE_URL,
    "declared_stack": "Vue, Nuxt",
    "repo_url": "https://github.com/ada/bakery",
}


@asynccontextmanager
async def make_client(
    db_session: AsyncSession, user: User | None, guard: UrlGuard
) -> AsyncGenerator[AsyncClient]:
    async def override_session() -> AsyncIterator[AsyncSession]:
        yield db_session

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_url_guard] = lambda: guard
    if user is not None:
        app.dependency_overrides[require_user] = lambda: user
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
async def client(
    db_session: AsyncSession, user_id: uuid.UUID, guard: UrlGuard
) -> AsyncIterator[AsyncClient]:
    user = await db_session.get(User, user_id)
    assert user is not None
    async with make_client(db_session, user, guard) as c:
        yield c


async def test_deliver_returns_delivered_order(client: AsyncClient, make_order: MakeOrder) -> None:
    order = await make_order(now=datetime.now(UTC))

    response = await client.post(f"/api/v1/orders/{order.id}/deliver", json=PAYLOAD)

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == str(order.id)
    assert body["status"] == "delivered"
    assert body["delivered_url"] == SITE_URL
    assert body["declared_stack"] == ["vue", "nuxt"]
    assert body["repo_url"] == "https://github.com/ada/bakery"
    assert body["delivered_at"] is not None


async def test_deliver_removes_nul_from_the_declared_stack(
    client: AsyncClient, make_order: MakeOrder
) -> None:
    order = await make_order(now=datetime.now(UTC))

    response = await client.post(
        f"/api/v1/orders/{order.id}/deliver", json=PAYLOAD | {"declared_stack": "Vue\u0000, Nuxt"}
    )

    assert response.status_code == 200
    assert response.json()["declared_stack"] == ["vue", "nuxt"]


async def test_deliver_without_repo_url_is_accepted(
    client: AsyncClient, make_order: MakeOrder
) -> None:
    order = await make_order(now=datetime.now(UTC))

    response = await client.post(
        f"/api/v1/orders/{order.id}/deliver", json={"url": SITE_URL, "declared_stack": "html"}
    )

    assert response.status_code == 200
    assert response.json()["repo_url"] is None


async def test_deliver_foreign_order_is_404(
    client: AsyncClient, make_order: MakeOrder, make_user: MakeUser
) -> None:
    other = await make_user("other@example.com")
    foreign = await make_order(owner=other, now=datetime.now(UTC))

    response = await client.post(f"/api/v1/orders/{foreign.id}/deliver", json=PAYLOAD)

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "ORDER_NOT_FOUND"


async def test_deliver_twice_is_409(client: AsyncClient, make_order: MakeOrder) -> None:
    order = await make_order(now=datetime.now(UTC))
    await client.post(f"/api/v1/orders/{order.id}/deliver", json=PAYLOAD)

    response = await client.post(f"/api/v1/orders/{order.id}/deliver", json=PAYLOAD)

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "DELIVERY_NOT_ALLOWED"


async def test_deliver_order_not_in_progress_is_409(
    client: AsyncClient, make_order: MakeOrder
) -> None:
    order = await make_order(OrderStatus.NEGOTIATING, now=datetime.now(UTC))

    response = await client.post(f"/api/v1/orders/{order.id}/deliver", json=PAYLOAD)

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "DELIVERY_NOT_ALLOWED"


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8000/",
        "http://169.254.169.254/latest/meta-data",
        "http://internal.example/",
    ],
)
async def test_deliver_unsafe_url_is_422(
    client: AsyncClient, make_order: MakeOrder, url: str
) -> None:
    order = await make_order(now=datetime.now(UTC))

    response = await client.post(f"/api/v1/orders/{order.id}/deliver", json={**PAYLOAD, "url": url})

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["code"] == "UNSAFE_URL"
    assert "10.0.0.5" not in detail["message"]


async def test_deliver_invalid_repo_url_is_422(client: AsyncClient, make_order: MakeOrder) -> None:
    order = await make_order(now=datetime.now(UTC))

    response = await client.post(
        f"/api/v1/orders/{order.id}/deliver",
        json={**PAYLOAD, "repo_url": "https://gitlab.com/ada/bakery"},
    )

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "DELIVERY_INVALID_REPO_URL"


@pytest.mark.parametrize(
    "overrides",
    [
        {"url": "https://site.example/" + "a" * 2048},
        {"declared_stack": "x" * 201},
        {"repo_url": "https://github.com/" + "a" * 2048},
        {"declared_stack": None},
    ],
)
async def test_deliver_rejects_oversized_or_missing_fields(
    client: AsyncClient, make_order: MakeOrder, overrides: dict[str, object]
) -> None:
    order = await make_order(now=datetime.now(UTC))

    response = await client.post(
        f"/api/v1/orders/{order.id}/deliver", json={**PAYLOAD, **overrides}
    )

    assert response.status_code == 422
    assert (await client.get(f"/api/v1/orders/{order.id}")).json()["status"] == "in_progress"


async def test_deliver_requires_auth(db_session: AsyncSession, guard: UrlGuard) -> None:
    async with make_client(db_session, None, guard) as c:
        response = await c.post(f"/api/v1/orders/{uuid.uuid4()}/deliver", json=PAYLOAD)

    assert response.status_code == 401


async def test_llms_txt_documents_deliver() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        response = await c.get("/llms.txt")

    assert "## POST /api/v1/orders/{order_id}/deliver" in response.text
    section = response.text.split("## POST /api/v1/orders/{order_id}/deliver", 1)[1]
    section = section.split("\n## ", 1)[0]
    assert "declared_stack" in section
    assert "repo_url" in section
    assert "`200`" in section
