from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from src.main import create_app

from tests.unit.subscriptions.test_router import wire


async def client_for(env: str, db_session: AsyncSession) -> AsyncClient:
    application = create_app(env)
    wire(application, db_session, None)
    return AsyncClient(transport=ASGITransport(app=application), base_url="http://test")


@pytest.fixture
async def dev_client(db_session: AsyncSession) -> AsyncIterator[AsyncClient]:
    async with await client_for("dev", db_session) as c:
        yield c


async def demo_headers(client: AsyncClient) -> dict[str, str]:
    response = await client.post("/api/v1/auth/demo")
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


async def test_demo_login_returns_token_pair(dev_client: AsyncClient) -> None:
    response = await dev_client.post("/api/v1/auth/demo")
    pair = response.json()
    me = await dev_client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {pair['access_token']}"}
    )

    assert response.status_code == 200
    assert pair["refresh_token"]
    assert me.json()["email"] == "demo@example.com"


@pytest.mark.parametrize("env", ["prod", "staging", ""])
async def test_demo_login_is_absent_outside_dev(db_session: AsyncSession, env: str) -> None:
    async with await client_for(env, db_session) as c:
        response = await c.post("/api/v1/auth/demo")
        llms = (await c.get("/llms.txt")).text

    assert response.status_code == 404
    assert "/api/v1/auth/demo" not in llms


async def test_demo_login_reuses_the_same_user(dev_client: AsyncClient) -> None:
    first = await dev_client.get("/api/v1/auth/me", headers=await demo_headers(dev_client))
    second = await dev_client.get("/api/v1/auth/me", headers=await demo_headers(dev_client))

    assert first.json()["id"] == second.json()["id"]


async def test_demo_login_creates_a_profile(dev_client: AsyncClient) -> None:
    profile = await dev_client.get("/api/v1/profile", headers=await demo_headers(dev_client))

    assert profile.status_code == 200
    assert profile.json()["grade"] == "junior"
    assert "vue" in profile.json()["stacks"]


async def test_demo_login_keeps_an_edited_profile(dev_client: AsyncClient) -> None:
    headers = await demo_headers(dev_client)
    edited = await dev_client.put(
        "/api/v1/profile",
        headers=headers,
        json={
            "grade": "junior_plus",
            "specialty": "web_developer",
            "stacks": ["html"],
            "bio": "mine",
            "email_notifications": False,
        },
    )
    assert edited.status_code == 200

    again = await dev_client.get("/api/v1/profile", headers=await demo_headers(dev_client))

    assert again.json()["bio"] == "mine"


async def test_llms_txt_lists_demo_login_in_dev(dev_client: AsyncClient) -> None:
    assert "/api/v1/auth/demo" in (await dev_client.get("/llms.txt")).text
