from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from src.core.database import get_session
from src.main import app
from src.modules.orders.models import OrderStatus
from src.modules.orders.repository import OrderRepository
from src.modules.orders.service import OrderService
from src.modules.users.dependencies import require_user
from src.modules.users.models import User

from tests.unit.orders.conftest import MakeLibraryOrder, MakeUser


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


async def test_apply_returns_201(client: AsyncClient, make_library_order: MakeLibraryOrder) -> None:
    entry = await make_library_order()

    response = await client.post("/api/v1/orders", json={"library_order_id": str(entry.id)})

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "applied"
    assert body["library_order_id"] == str(entry.id)
    assert body["brief"].startswith("We are ")


async def test_apply_twice_is_409(
    client: AsyncClient, make_library_order: MakeLibraryOrder
) -> None:
    entry = await make_library_order()
    payload = {"library_order_id": str(entry.id)}
    await client.post("/api/v1/orders", json=payload)

    response = await client.post("/api/v1/orders", json=payload)

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "ORDER_ALREADY_TAKEN"


async def test_apply_unknown_library_order_is_404(client: AsyncClient) -> None:
    response = await client.post("/api/v1/orders", json={"library_order_id": str(uuid.uuid4())})

    assert response.status_code == 404


async def test_list_and_get_own_orders(
    client: AsyncClient, make_library_order: MakeLibraryOrder
) -> None:
    entry = await make_library_order()
    created = (await client.post("/api/v1/orders", json={"library_order_id": str(entry.id)})).json()

    listed = await client.get("/api/v1/orders")
    got = await client.get(f"/api/v1/orders/{created['id']}")

    assert [o["id"] for o in listed.json()] == [created["id"]]
    assert got.status_code == 200 and got.json()["id"] == created["id"]


async def test_get_foreign_or_missing_order_is_404(
    client: AsyncClient,
    db_session: AsyncSession,
    make_user: MakeUser,
    make_library_order: MakeLibraryOrder,
) -> None:
    other = await make_user("other@example.com")
    entry = await make_library_order()
    foreign = await OrderRepository(db_session).create(
        user_id=other,
        library_order_id=entry.id,
        client_name="X Y",
        title="t",
        brief="b",
        created_at=datetime.now(UTC),
    )

    assert (await client.get(f"/api/v1/orders/{foreign.id}")).status_code == 404
    missing = await client.get(f"/api/v1/orders/{uuid.uuid4()}")
    assert missing.status_code == 404
    assert missing.json()["detail"]["code"] == "ORDER_NOT_FOUND"


async def test_orders_require_auth(db_session: AsyncSession) -> None:
    async def override_session() -> AsyncIterator[AsyncSession]:
        yield db_session

    app.dependency_overrides[get_session] = override_session
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        response = await c.get("/api/v1/orders")
    app.dependency_overrides.clear()

    assert response.status_code == 401


async def test_llms_txt_documents_orders() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        response = await c.get("/llms.txt")

    assert "/api/v1/orders" in response.text


async def _agreed_order_id(
    client: AsyncClient,
    order_service: OrderService,
    user_id: uuid.UUID,
    make_library_order: MakeLibraryOrder,
) -> uuid.UUID:
    entry = await make_library_order()
    created = (await client.post("/api/v1/orders", json={"library_order_id": str(entry.id)})).json()
    order_id = uuid.UUID(created["id"])
    await order_service.transition(order_id, OrderStatus.NEGOTIATING)
    await order_service.record_terms(
        order_id, user_id, price_cents=9000, deadline_days=3, scope="Landing"
    )
    return order_id


async def test_confirm_returns_in_progress_order(
    client: AsyncClient,
    order_service: OrderService,
    user_id: uuid.UUID,
    make_library_order: MakeLibraryOrder,
) -> None:
    order_id = await _agreed_order_id(client, order_service, user_id, make_library_order)

    response = await client.post(f"/api/v1/orders/{order_id}/confirm")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "in_progress"
    assert body["deadline_at"] is not None


async def test_confirm_missing_order_is_404(client: AsyncClient) -> None:
    response = await client.post(f"/api/v1/orders/{uuid.uuid4()}/confirm")

    assert response.status_code == 404


async def test_confirm_without_agreed_terms_is_409(
    client: AsyncClient, make_library_order: MakeLibraryOrder
) -> None:
    entry = await make_library_order()
    created = (await client.post("/api/v1/orders", json={"library_order_id": str(entry.id)})).json()

    response = await client.post(f"/api/v1/orders/{created['id']}/confirm")

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "ORDER_TERMS_NOT_AGREED"


async def test_confirm_twice_is_409(
    client: AsyncClient,
    order_service: OrderService,
    user_id: uuid.UUID,
    make_library_order: MakeLibraryOrder,
) -> None:
    order_id = await _agreed_order_id(client, order_service, user_id, make_library_order)
    await client.post(f"/api/v1/orders/{order_id}/confirm")

    response = await client.post(f"/api/v1/orders/{order_id}/confirm")

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "ORDER_INVALID_TRANSITION"


async def test_confirm_requires_auth(db_session: AsyncSession) -> None:
    async def override_session() -> AsyncIterator[AsyncSession]:
        yield db_session

    app.dependency_overrides[get_session] = override_session
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        response = await c.post(f"/api/v1/orders/{uuid.uuid4()}/confirm")
    app.dependency_overrides.clear()

    assert response.status_code == 401


async def test_llms_txt_documents_confirm() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        response = await c.get("/llms.txt")

    assert "/api/v1/orders/{order_id}/confirm" in response.text
