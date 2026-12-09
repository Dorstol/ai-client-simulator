from __future__ import annotations

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import get_session
from src.modules.profiles.dependencies import get_profile_service
from src.modules.profiles.service import ProfileService
from src.modules.users.exceptions import AccessTokenInvalid
from src.modules.users.google_client import GoogleClient
from src.modules.users.models import User
from src.modules.users.repository import UserRepository, UserTokenRepository
from src.modules.users.service import AuthService, DemoLoginService, UserService

bearer_scheme = HTTPBearer(auto_error=False)


def get_google_client() -> GoogleClient:
    return GoogleClient()


async def get_auth_service(
    session: AsyncSession = Depends(get_session),
    google_client: GoogleClient = Depends(get_google_client),
) -> AuthService:
    return AuthService(
        session, UserRepository(session), UserTokenRepository(session), google_client
    )


async def get_demo_login_service(
    auth_service: AuthService = Depends(get_auth_service),
    profile_service: ProfileService = Depends(get_profile_service),
) -> DemoLoginService:
    return DemoLoginService(auth_service, profile_service)


def build_user_service(session: AsyncSession) -> UserService:
    return UserService(session, UserRepository(session))


async def get_user_service(session: AsyncSession = Depends(get_session)) -> UserService:
    return build_user_service(session)


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    auth_service: AuthService = Depends(get_auth_service),
) -> User | None:
    if credentials is None:
        return None
    return await auth_service.authenticate(credentials.credentials)


async def require_user(user: User | None = Depends(get_current_user)) -> User:
    if user is None:
        raise AccessTokenInvalid()
    return user
