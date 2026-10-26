from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from src.core.database import get_session
from src.main import app
from src.modules.chat.service import ChatService
from src.modules.orders.models import OrderStatus
from src.modules.users.dependencies import require_user
from src.modules.users.models import User

from tests.unit.chat.conftest import MakeOrder, MakeUser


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


def messages_url(order_id: uuid.UUID) -> str:
    return f"/api/v1/orders/{order_id}/messages"


async def test_post_message_returns_201(client: AsyncClient, make_order: MakeOrder) -> None:
    order = await make_order(OrderStatus.APPLIED)

    response = await client.post(messages_url(order.id), json={"text": " Hi there "})

    assert response.status_code == 201
    body = response.json()
    assert body["role"] == "user"
    assert body["content"] == "Hi there"
    assert set(body) == {"id", "role", "content", "deliver_at"}


async def test_get_messages_returns_visible_messages_only(
    client: AsyncClient, chat_service: ChatService, make_order: MakeOrder
) -> None:
    order = await make_order(OrderStatus.NEGOTIATING)
    await client.post(messages_url(order.id), json={"text": "Hello"})
    now = datetime.now(UTC)
    shown = await chat_service.post_client_message(order.id, "Hi!", now=now - timedelta(minutes=1))
    await chat_service.post_client_message(order.id, "Not yet", now=now, delay_seconds=3600)

    response = await client.get(messages_url(order.id))

    assert response.status_code == 200
    body = response.json()
    assert [m["content"] for m in body] == ["Hi!", "Hello"]
    assert [m["role"] for m in body] == ["client", "user"]
    assert body[0]["id"] == str(shown.id)


async def test_get_messages_after_filters_older_messages(
    client: AsyncClient, chat_service: ChatService, make_order: MakeOrder
) -> None:
    order = await make_order(OrderStatus.NEGOTIATING)
    now = datetime.now(UTC)
    old = await chat_service.post_client_message(order.id, "old", now=now - timedelta(hours=2))
    new = await chat_service.post_client_message(order.id, "new", now=now - timedelta(hours=1))

    response = await client.get(
        messages_url(order.id), params={"after": old.deliver_at.isoformat()}
    )

    assert response.status_code == 200
    assert [m["id"] for m in response.json()] == [str(new.id)]


async def test_get_messages_rejects_naive_after(client: AsyncClient, make_order: MakeOrder) -> None:
    order = await make_order(OrderStatus.NEGOTIATING)

    response = await client.get(messages_url(order.id), params={"after": "2026-10-26T12:00:00"})

    assert response.status_code == 422


async def test_foreign_or_missing_order_is_404(
    client: AsyncClient, make_order: MakeOrder, make_user: MakeUser
) -> None:
    stranger = await make_user("stranger@example.com")
    foreign = await make_order(OrderStatus.NEGOTIATING, owner_id=stranger)

    posted = await client.post(messages_url(foreign.id), json={"text": "Hi"})
    listed = await client.get(messages_url(foreign.id))
    missing = await client.get(messages_url(uuid.uuid4()))

    assert posted.status_code == 404
    assert posted.json()["detail"]["code"] == "ORDER_NOT_FOUND"
    assert listed.status_code == 404
    assert missing.status_code == 404


async def test_post_to_closed_order_is_409(client: AsyncClient, make_order: MakeOrder) -> None:
    order = await make_order(OrderStatus.EXPIRED)

    response = await client.post(messages_url(order.id), json={"text": "Still there?"})

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "CHAT_CLOSED"


async def test_post_blank_message_is_422(client: AsyncClient, make_order: MakeOrder) -> None:
    order = await make_order(OrderStatus.NEGOTIATING)

    response = await client.post(messages_url(order.id), json={"text": "   "})

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "CHAT_MESSAGE_INVALID"


async def test_messages_require_auth(db_session: AsyncSession) -> None:
    async def override_session() -> AsyncIterator[AsyncSession]:
        yield db_session

    app.dependency_overrides[get_session] = override_session
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        listed = await c.get(messages_url(uuid.uuid4()))
        posted = await c.post(messages_url(uuid.uuid4()), json={"text": "Hi"})
    app.dependency_overrides.clear()

    assert listed.status_code == 401
    assert posted.status_code == 401


async def test_llms_txt_documents_message_routes() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        response = await c.get("/llms.txt")

    assert "## GET /api/v1/orders/{order_id}/messages" in response.text
    assert "## POST /api/v1/orders/{order_id}/messages" in response.text
    assert "`after` (query, optional)" in response.text
