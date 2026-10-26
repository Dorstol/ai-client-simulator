from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal
from urllib.parse import urlencode

from beartype import beartype
from jose import JWTError, jwt
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import settings
from src.modules.users.exceptions import AccessTokenInvalid, RefreshInvalid
from src.modules.users.google_client import GoogleClient
from src.modules.users.models import User
from src.modules.users.repository import UserRepository, UserTokenRepository
from src.modules.users.schemas import TokenPair

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/auth"
TokenType = Literal["access", "refresh"]


@beartype
class UserService:
    def __init__(self, session: AsyncSession, repository: UserRepository) -> None:
        self.session = session
        self.repository = repository

    async def get(self, user_id: uuid.UUID) -> User | None:
        return await self.repository.get(user_id)


@beartype
class AuthService:
    def __init__(
        self,
        session: AsyncSession,
        user_repository: UserRepository,
        token_repository: UserTokenRepository,
        google_client: GoogleClient,
    ) -> None:
        self.session = session
        self.users = user_repository
        self.tokens = token_repository
        self.google = google_client

    def google_login_url(self) -> str:
        params = {
            "client_id": settings.google_client_id,
            "redirect_uri": settings.google_redirect_uri,
            "response_type": "code",
            "scope": "openid email profile",
            "access_type": "offline",
            "prompt": "select_account",
        }
        return f"{GOOGLE_AUTH_URL}?{urlencode(params)}"

    async def exchange_code(self, code: str) -> TokenPair:
        profile = await self.google.fetch_profile(code)
        user = await self.users.upsert_by_email(
            profile.email, profile.name, profile.picture, profile.id
        )
        pair, access_exp, refresh_exp = self._issue(user.email)
        await self.tokens.create(
            user.id, pair.access_token, access_exp, pair.refresh_token, refresh_exp
        )
        await self.session.commit()
        return pair

    async def refresh(self, refresh_token: str) -> TokenPair:
        email = self._decode(refresh_token, "refresh")
        stored = await self.tokens.get_by_refresh_token(refresh_token)
        if email is None or stored is None:
            raise RefreshInvalid()
        if stored.refresh_token_expires_at <= datetime.now(UTC):
            raise RefreshInvalid()
        pair, access_exp, refresh_exp = self._issue(email)
        rotated = await self.tokens.rotate_if_current(
            refresh_token, pair.access_token, access_exp, pair.refresh_token, refresh_exp
        )
        if rotated is None:
            raise RefreshInvalid()
        await self.session.commit()
        return pair

    async def authenticate(self, access_token: str) -> User:
        email = self._decode(access_token, "access")
        stored = await self.tokens.get_by_access_token(access_token)
        if email is None or stored is None:
            raise AccessTokenInvalid()
        user = await self.users.get(stored.user_id)
        if user is None or user.email != email:
            raise AccessTokenInvalid()
        return user

    async def logout(self, user_id: uuid.UUID) -> None:
        await self.tokens.delete_for_user(user_id)
        await self.session.commit()

    def _issue(self, email: str) -> tuple[TokenPair, datetime, datetime]:
        now = datetime.now(UTC)
        access_exp = now + timedelta(minutes=settings.access_token_expire_minutes)
        refresh_exp = now + timedelta(days=settings.refresh_token_expire_days)
        pair = TokenPair(
            access_token=self._encode(email, "access", access_exp),
            refresh_token=self._encode(email, "refresh", refresh_exp),
        )
        return pair, access_exp, refresh_exp

    def _encode(self, email: str, token_type: TokenType, expires_at: datetime) -> str:
        payload = {
            "sub": email,
            "type": token_type,
            "exp": expires_at,
            "jti": uuid.uuid4().hex,
        }
        return str(jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm))

    def _decode(self, token: str, expected_type: TokenType) -> str | None:
        try:
            payload = jwt.decode(
                token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm]
            )
        except JWTError:
            return None
        subject = payload.get("sub")
        if payload.get("type") != expected_type or not isinstance(subject, str):
            return None
        return subject
