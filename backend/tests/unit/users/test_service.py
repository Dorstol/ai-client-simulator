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
from src.modules.users.exceptions import (
    AccessTokenInvalid,
    GoogleAccountConflict,
    GoogleEmailUnverified,
    RefreshInvalid,
)
from src.modules.users.models import User
from src.modules.users.repository import UserRepository, UserTokenRepository
from src.modules.users.schemas import GoogleProfile
from src.modules.users.service import AuthService, UserService


async def _user_count(session: AsyncSession) -> int:
    return await session.scalar(select(func.count()).select_from(User)) or 0


def profile(**changes: object) -> GoogleProfile:
    base = GoogleProfile(
        id="google-123", email="ada@example.com", verified_email=True, name="Ada", picture=None
    )
    return base.model_copy(update=changes)


def test_google_login_url_contains_client_and_scope(auth_service: AuthService) -> None:
    url = auth_service.google_login_url()

    assert url.startswith("https://accounts.google.com/o/oauth2/auth?")
    assert "response_type=code" in url
    assert "openid+email+profile" in url
    assert "state=" not in url


def test_google_login_url_carries_the_state(auth_service: AuthService) -> None:
    url = auth_service.google_login_url(state="s3cr3t-state")

    assert "state=s3cr3t-state" in url


async def test_unverified_google_email_is_rejected(
    auth_service: AuthService, google_client: AsyncMock, db_session: AsyncSession
) -> None:
    google_client.fetch_profile.return_value = profile(verified_email=False)

    with pytest.raises(GoogleEmailUnverified):
        await auth_service.exchange_code("c1")

    assert await _user_count(db_session) == 0


async def test_login_finds_the_user_by_google_id_after_an_email_change(
    auth_service: AuthService, google_client: AsyncMock, db_session: AsyncSession
) -> None:
    first = await auth_service.authenticate((await auth_service.exchange_code("c1")).access_token)
    google_client.fetch_profile.return_value = profile(email="ada@new.example.com")

    pair = await auth_service.exchange_code("c2")

    user = await auth_service.authenticate(pair.access_token)
    assert user.id == first.id
    assert user.email == "ada@new.example.com"
    assert await _user_count(db_session) == 1


async def test_email_change_to_an_address_another_account_holds_keeps_the_old_email(
    auth_service: AuthService,
    google_client: AsyncMock,
    user_repo: UserRepository,
    db_session: AsyncSession,
) -> None:
    first = await auth_service.authenticate((await auth_service.exchange_code("c1")).access_token)
    other = await user_repo.create("grace@example.com", "Grace", None, "google-999")
    google_client.fetch_profile.return_value = profile(email="grace@example.com")

    pair = await auth_service.exchange_code("c2")

    user = await auth_service.authenticate(pair.access_token)
    assert user.id == first.id
    assert user.email == "ada@example.com"
    await db_session.refresh(other)
    assert (other.email, other.google_id) == ("grace@example.com", "google-999")


async def test_other_google_account_with_a_known_email_cannot_take_over_the_row(
    auth_service: AuthService,
    google_client: AsyncMock,
    user_repo: UserRepository,
    db_session: AsyncSession,
) -> None:
    owner = await user_repo.create("ada@example.com", "Ada", None, "google-original")
    google_client.fetch_profile.return_value = profile(id="google-attacker")

    with pytest.raises(GoogleAccountConflict):
        await auth_service.exchange_code("c1")

    await db_session.refresh(owner)
    assert owner.google_id == "google-original"
    assert await _user_count(db_session) == 1


async def test_refresh_after_an_email_change_issues_usable_tokens(
    auth_service: AuthService, google_client: AsyncMock
) -> None:
    pair = await auth_service.exchange_code("c1")
    google_client.fetch_profile.return_value = profile(email="ada@new.example.com")
    await auth_service.exchange_code("c2")

    with freeze_time(datetime.now(UTC) + timedelta(seconds=5)):
        refreshed = await auth_service.refresh(pair.refresh_token)

    assert (await auth_service.authenticate(refreshed.access_token)).email == "ada@new.example.com"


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
        id="google-123",
        email="ada@example.com",
        verified_email=True,
        name="Ada L",
        picture="https://pic/2.png",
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


async def test_user_service_sets_the_locale(
    auth_service: AuthService, user_service: UserService
) -> None:
    user = await auth_service.authenticate((await auth_service.exchange_code("c1")).access_token)

    updated = await user_service.set_locale(user.id, "es")

    assert updated.locale == "es"
    fetched = await user_service.get(user.id)
    assert fetched is not None and fetched.locale == "es"
