from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from freezegun import freeze_time
from jose import jwt
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from src.core.config import settings
from src.modules.users.exceptions import AccessTokenInvalid, RefreshInvalid
from src.modules.users.models import User
from src.modules.users.repository import UserTokenRepository
from src.modules.users.schemas import GoogleProfile
from src.modules.users.service import AuthService, UserService


async def _user_count(session: AsyncSession) -> int:
    return await session.scalar(select(func.count()).select_from(User)) or 0


def test_google_login_url_contains_client_and_scope(auth_service: AuthService) -> None:
    url = auth_service.google_login_url()

    assert url.startswith("https://accounts.google.com/o/oauth2/auth?")
    assert "response_type=code" in url
    assert "openid+email+profile" in url


async def test_exchange_code_creates_user_on_first_login(
    auth_service: AuthService, google_client: AsyncMock, db_session: AsyncSession
) -> None:
    pair = await auth_service.exchange_code("code-1")

    google_client.fetch_profile.assert_awaited_once_with("code-1")
    assert await _user_count(db_session) == 1
    user = await auth_service.authenticate(pair.access_token)
    assert user.email == "ada@example.com"
    assert user.name == "Ada"


async def test_exchange_code_updates_name_and_picture_on_second_login(
    auth_service: AuthService, google_client: AsyncMock, db_session: AsyncSession
) -> None:
    first = await auth_service.exchange_code("c1")
    first_user = await auth_service.authenticate(first.access_token)
    google_client.fetch_profile.return_value = GoogleProfile(
        id="google-123", email="ada@example.com", name="Ada L", picture="https://pic/2.png"
    )

    second = await auth_service.exchange_code("c2")

    second_user = await auth_service.authenticate(second.access_token)
    assert second_user.id == first_user.id
    assert (second_user.name, second_user.picture) == ("Ada L", "https://pic/2.png")
    assert await _user_count(db_session) == 1


async def test_refresh_rotates_tokens_and_invalidates_old(auth_service: AuthService) -> None:
    pair = await auth_service.exchange_code("c1")

    with freeze_time(datetime.now(UTC) + timedelta(seconds=5)):
        new_pair = await auth_service.refresh(pair.refresh_token)

    assert new_pair.refresh_token != pair.refresh_token
    assert new_pair.access_token != pair.access_token
    with pytest.raises(RefreshInvalid):
        await auth_service.refresh(pair.refresh_token)
    with pytest.raises(AccessTokenInvalid):
        await auth_service.authenticate(pair.access_token)
    assert (await auth_service.authenticate(new_pair.access_token)).email == "ada@example.com"


async def test_refresh_rejects_access_token(auth_service: AuthService) -> None:
    pair = await auth_service.exchange_code("c1")

    with pytest.raises(RefreshInvalid):
        await auth_service.refresh(pair.access_token)


async def test_authenticate_rejects_refresh_token(auth_service: AuthService) -> None:
    pair = await auth_service.exchange_code("c1")

    with pytest.raises(AccessTokenInvalid):
        await auth_service.authenticate(pair.refresh_token)


async def test_refresh_rejects_expired_refresh_token(auth_service: AuthService) -> None:
    pair = await auth_service.exchange_code("c1")

    with freeze_time(datetime.now(UTC) + timedelta(days=settings.refresh_token_expire_days + 1)):
        with pytest.raises(RefreshInvalid):
            await auth_service.refresh(pair.refresh_token)


async def test_refresh_rejects_unsigned_garbage(auth_service: AuthService) -> None:
    forged = jwt.encode({"sub": "x", "type": "refresh"}, "wrong-secret", algorithm="HS256")

    with pytest.raises(RefreshInvalid):
        await auth_service.refresh(forged)


async def test_logout_revokes_tokens(auth_service: AuthService) -> None:
    pair = await auth_service.exchange_code("c1")
    user = await auth_service.authenticate(pair.access_token)

    await auth_service.logout(user.id)

    with pytest.raises(AccessTokenInvalid):
        await auth_service.authenticate(pair.access_token)
    with pytest.raises(RefreshInvalid):
        await auth_service.refresh(pair.refresh_token)


async def test_user_service_get_returns_user_or_none(
    auth_service: AuthService, user_service: UserService
) -> None:
    pair = await auth_service.exchange_code("c1")
    user = await auth_service.authenticate(pair.access_token)

    assert (await user_service.get(user.id)) == user
    assert await user_service.get(uuid.uuid4()) is None


async def test_refresh_with_stale_read_still_fails_when_token_already_rotated(
    auth_service: AuthService, token_repo: UserTokenRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    pair = await auth_service.exchange_code("c1")
    stale = await token_repo.get_by_refresh_token(pair.refresh_token)
    with freeze_time(datetime.now(UTC) + timedelta(seconds=5)):
        winner = await auth_service.refresh(pair.refresh_token)
    monkeypatch.setattr(token_repo, "get_by_refresh_token", AsyncMock(return_value=stale))

    with pytest.raises(RefreshInvalid):
        await auth_service.refresh(pair.refresh_token)

    assert (await auth_service.authenticate(winner.access_token)).email == "ada@example.com"
    with pytest.raises(AccessTokenInvalid):
        await auth_service.authenticate(pair.access_token)
