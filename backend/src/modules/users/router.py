from __future__ import annotations

from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Response
from fastapi.responses import RedirectResponse

from src.core.config import settings
from src.modules.users.dependencies import get_auth_service, require_user
from src.modules.users.models import User
from src.modules.users.schemas import (
    GoogleCodeRequest,
    GoogleLoginResponse,
    RefreshRequest,
    TokenPair,
    UserResponse,
)
from src.modules.users.service import AuthService

router = APIRouter(prefix="/auth", tags=["auth"])


@router.get("/google/login", response_model=GoogleLoginResponse)
async def google_login(
    auth_service: AuthService = Depends(get_auth_service),
) -> GoogleLoginResponse:
    return GoogleLoginResponse(url=auth_service.google_login_url())


@router.get("/google/callback", status_code=302, response_class=RedirectResponse)
async def google_callback_redirect(code: str, state: str | None = None) -> RedirectResponse:
    params = {"code": code} | ({"state": state} if state else {})
    return RedirectResponse(
        f"{settings.frontend_url}/auth/google/callback?{urlencode(params)}", status_code=302
    )


@router.post("/google/callback", response_model=TokenPair)
async def google_callback(
    body: GoogleCodeRequest, auth_service: AuthService = Depends(get_auth_service)
) -> TokenPair:
    return await auth_service.exchange_code(body.code)


@router.post("/refresh", response_model=TokenPair)
async def refresh(
    body: RefreshRequest, auth_service: AuthService = Depends(get_auth_service)
) -> TokenPair:
    return await auth_service.refresh(body.refresh_token)


@router.get("/me", response_model=UserResponse)
async def me(user: User = Depends(require_user)) -> UserResponse:
    return UserResponse.model_validate(user)


@router.post("/logout", status_code=204)
async def logout(
    user: User = Depends(require_user), auth_service: AuthService = Depends(get_auth_service)
) -> Response:
    await auth_service.logout(user.id)
    return Response(status_code=204)
