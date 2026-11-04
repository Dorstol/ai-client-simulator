from __future__ import annotations

import uuid
from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from src.core.database import get_session
from src.main import app
from src.modules.users.dependencies import require_user
from src.modules.users.models import User

BODY = {
    "grade": "junior",
    "specialty": "web_developer",
    "stacks": ["Python", "python", "Vue"],
    "bio": "Hi",
    "email_notifications": False,
}


@pytest.fixture
async def user(db_session: AsyncSession, sample_user_id: uuid.UUID) -> User:
    found = await db_session.get(User, sample_user_id)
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


async def test_get_profile_404_when_missing(client: AsyncClient) -> None:
    response = await client.get("/api/v1/profile")

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "PROFILE_NOT_FOUND"


async def test_put_then_get_profile(client: AsyncClient) -> None:
    put = await client.put("/api/v1/profile", json=BODY)
    assert put.status_code == 200
    assert put.json()["stacks"] == ["python", "vue"]

    got = await client.get("/api/v1/profile")
    assert got.status_code == 200
    assert got.json()["grade"] == "junior"
    assert got.json()["email_notifications"] is False


async def test_put_empty_stacks_is_422(client: AsyncClient) -> None:
    response = await client.put("/api/v1/profile", json=BODY | {"stacks": []})

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "PROFILE_INVALID"


async def test_profile_requires_auth(db_session: AsyncSession) -> None:
    async def override_session() -> AsyncIterator[AsyncSession]:
        yield db_session

    app.dependency_overrides[get_session] = override_session
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        response = await c.get("/api/v1/profile")
    app.dependency_overrides.clear()

    assert response.status_code == 401


async def test_llms_txt_documents_profile() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        response = await c.get("/llms.txt")

    assert "/api/v1/profile" in response.text


@pytest.mark.parametrize(
    "changes",
    [
        {"stacks": [f"stack-{index}" for index in range(21)]},
        {"stacks": ["x" * 51]},
        {"bio": "b" * 2001},
    ],
    ids=["too-many-stacks", "stack-too-long", "bio-too-long"],
)
async def test_put_profile_rejects_oversized_fields(
    client: AsyncClient, changes: dict[str, object]
) -> None:
    response = await client.put("/api/v1/profile", json=BODY | changes)

    assert response.status_code == 422


async def test_put_profile_accepts_fields_at_their_limits(client: AsyncClient) -> None:
    body = BODY | {"stacks": [f"s{index}" + "x" * 40 for index in range(20)], "bio": "b" * 2000}

    response = await client.put("/api/v1/profile", json=body)

    assert response.status_code == 200
