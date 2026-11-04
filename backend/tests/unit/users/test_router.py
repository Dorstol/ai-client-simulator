from __future__ import annotations

from collections.abc import AsyncIterator
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from src.core.config import settings
from src.core.database import get_session
from src.main import app
from src.modules.users.dependencies import get_google_client
from src.modules.users.schemas import GoogleProfile


@pytest.fixture
async def client(db_session: AsyncSession, google_client: AsyncMock) -> AsyncIterator[AsyncClient]:
    async def override_session() -> AsyncIterator[AsyncSession]:
        yield db_session

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_google_client] = lambda: google_client
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()


async def test_login_returns_google_url(client: AsyncClient) -> None:
    response = await client.get("/api/v1/auth/google/login")

    assert response.status_code == 200
    assert response.json()["url"].startswith("https://accounts.google.com/")


async def test_login_passes_the_state_to_google(client: AsyncClient) -> None:
    response = await client.get("/api/v1/auth/google/login?state=abc_DEF-123")

    assert response.status_code == 200
    assert "state=abc_DEF-123" in response.json()["url"]


@pytest.mark.parametrize("state", ["has space", "x" * 129, "semi;colon"])
async def test_login_rejects_a_malformed_state(client: AsyncClient, state: str) -> None:
    response = await client.get("/api/v1/auth/google/login", params={"state": state})

    assert response.status_code == 422


async def test_get_callback_forwards_a_denied_consent_to_the_frontend(client: AsyncClient) -> None:
    response = await client.get("/api/v1/auth/google/callback?error=access_denied&state=xyz")

    assert response.status_code == 302
    assert response.headers["location"] == (
        f"{settings.frontend_url}/auth/google/callback?state=xyz&error=access_denied"
    )


async def test_get_callback_without_code_or_error_forwards_an_error(client: AsyncClient) -> None:
    response = await client.get("/api/v1/auth/google/callback")

    assert response.status_code == 302
    assert response.headers["location"] == (
        f"{settings.frontend_url}/auth/google/callback?error=missing_code"
    )


async def test_post_callback_with_unverified_email_is_a_domain_error(
    client: AsyncClient, google_client: AsyncMock
) -> None:
    google_client.fetch_profile.return_value = GoogleProfile(
        id="g", email="ada@example.com", verified_email=False, name="Ada"
    )

    response = await client.post("/api/v1/auth/google/callback", json={"code": "abc"})

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "GOOGLE_EMAIL_UNVERIFIED"


async def test_get_callback_redirects_to_frontend_with_code_and_state(
    client: AsyncClient,
) -> None:
    response = await client.get("/api/v1/auth/google/callback?code=abc&state=xyz")

    assert response.status_code == 302
    assert response.headers["location"] == (
        f"{settings.frontend_url}/auth/google/callback?code=abc&state=xyz"
    )


async def test_post_callback_me_refresh_logout_flow(client: AsyncClient) -> None:
    login = await client.post("/api/v1/auth/google/callback", json={"code": "abc"})
    assert login.status_code == 200
    tokens = login.json()
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}

    me = await client.get("/api/v1/auth/me", headers=headers)
    assert me.status_code == 200 and me.json()["email"] == "ada@example.com"

    refreshed = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
    )
    assert refreshed.status_code == 200
    new_headers = {"Authorization": f"Bearer {refreshed.json()['access_token']}"}

    assert (await client.post("/api/v1/auth/logout", headers=new_headers)).status_code == 204
    after = await client.get("/api/v1/auth/me", headers=new_headers)
    assert after.status_code == 401
    assert after.json()["detail"]["code"] == "TOKEN_INVALID"


async def test_me_without_token_is_401(client: AsyncClient) -> None:
    response = await client.get("/api/v1/auth/me")

    assert response.status_code == 401


async def test_refresh_with_bad_token_is_401(client: AsyncClient) -> None:
    response = await client.post("/api/v1/auth/refresh", json={"refresh_token": "junk"})

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "REFRESH_INVALID"


async def test_post_callback_rejects_an_oversized_code(client: AsyncClient) -> None:
    response = await client.post("/api/v1/auth/google/callback", json={"code": "c" * 2049})

    assert response.status_code == 422


async def test_refresh_rejects_an_oversized_token(client: AsyncClient) -> None:
    response = await client.post("/api/v1/auth/refresh", json={"refresh_token": "t" * 4097})

    assert response.status_code == 422


async def test_patch_me_updates_the_locale(client: AsyncClient) -> None:
    tokens = (await client.post("/api/v1/auth/google/callback", json={"code": "abc"})).json()
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}

    response = await client.patch("/api/v1/auth/me", json={"locale": "pt"}, headers=headers)

    assert response.status_code == 200
    assert response.json()["locale"] == "pt"
    assert (await client.get("/api/v1/auth/me", headers=headers)).json()["locale"] == "pt"


@pytest.mark.parametrize("locale", ["de", "EN", "", "en-US"])
async def test_patch_me_rejects_an_unsupported_locale(client: AsyncClient, locale: str) -> None:
    tokens = (await client.post("/api/v1/auth/google/callback", json={"code": "abc"})).json()
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}

    response = await client.patch("/api/v1/auth/me", json={"locale": locale}, headers=headers)

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "VALIDATION_ERROR"


async def test_patch_me_requires_auth(client: AsyncClient) -> None:
    response = await client.patch("/api/v1/auth/me", json={"locale": "ru"})

    assert response.status_code == 401
