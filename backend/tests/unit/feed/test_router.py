from __future__ import annotations

import uuid
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from src.core.database import get_session
from src.main import app
from src.modules.users.dependencies import require_user
from src.modules.users.models import User

from tests.unit.feed.conftest import MakeEntry, MakeProfiledUser


@asynccontextmanager
async def make_client(db_session: AsyncSession, user: User | None) -> AsyncGenerator[AsyncClient]:
    async def override_session() -> AsyncIterator[AsyncSession]:
        yield db_session

    app.dependency_overrides[get_session] = override_session
    if user is not None:
        app.dependency_overrides[require_user] = lambda: user
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
async def client(db_session: AsyncSession, user_id: uuid.UUID) -> AsyncIterator[AsyncClient]:
    user = await db_session.get(User, user_id)
    assert user is not None
    async with make_client(db_session, user) as c:
        yield c


async def test_feed_returns_simulated_items(client: AsyncClient, make_entry: MakeEntry) -> None:
    entry = await make_entry("one")

    response = await client.get("/api/v1/feed")

    assert response.status_code == 200
    [item] = response.json()
    assert item["library_order_id"] == str(entry.id)
    assert item["simulated"] is True
    assert item["brief"].startswith("We are ") and item["brief"].endswith("It must be fast.")
    assert {"response_count", "lowest_bid_cents", "viewers_now", "client_online"} <= set(
        item["competition"]
    )


async def test_feed_applies_query_filters_and_pagination(
    client: AsyncClient, make_entry: MakeEntry
) -> None:
    await make_entry("py", stacks=["python", "fastapi"], deadline_days=3)
    await make_entry("slow", stacks=["python"], deadline_days=30)

    filtered = await client.get(
        "/api/v1/feed?stacks=fastapi,go&max_deadline_days=7&difficulty=easy&budget_min=1000"
        "&budget_max=20000"
    )
    paged = await client.get("/api/v1/feed?limit=1&offset=1")

    assert len(filtered.json()) == 1
    assert len(paged.json()) == 1


@pytest.mark.parametrize(
    "query",
    [
        "difficulty=hard",
        "budget_min=-1",
        "budget_min=500&budget_max=100",
        "max_deadline_days=0",
        "limit=0",
        "limit=101",
        "offset=-1",
        "stacks=,",
        "budget_min=abc",
    ],
)
async def test_feed_rejects_invalid_query_with_422(client: AsyncClient, query: str) -> None:
    response = await client.get(f"/api/v1/feed?{query}")

    assert response.status_code == 422


async def test_feed_without_profile_is_409(
    db_session: AsyncSession, make_user: MakeProfiledUser
) -> None:
    bare = await make_user("bare@example.com", grade=None)
    user = await db_session.get(User, bare)
    assert user is not None
    async with make_client(db_session, user) as c:
        response = await c.get("/api/v1/feed")

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "FEED_PROFILE_REQUIRED"


async def test_feed_requires_auth(db_session: AsyncSession) -> None:
    async with make_client(db_session, None) as c:
        response = await c.get("/api/v1/feed")

    assert response.status_code == 401


async def test_llms_txt_documents_feed() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        response = await c.get("/llms.txt")

    assert "/api/v1/feed" in response.text
