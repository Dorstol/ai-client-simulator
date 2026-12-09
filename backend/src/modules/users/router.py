from __future__ import annotations

from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import RedirectResponse

from src.core.config import settings
from src.modules.users.dependencies import (
    get_auth_service,
    get_demo_login_service,
    get_user_service,
    require_user,
)
from src.modules.users.models import User
from src.modules.users.schemas import (
    GoogleCodeRequest,
    GoogleLoginResponse,
    RefreshRequest,
    TokenPair,
    UserLocaleUpdate,
    UserResponse,
)
from src.modules.users.service import AuthService, DemoLoginService, UserService

router = APIRouter(prefix="/auth", tags=["auth"])
demo_router = APIRouter(prefix="/auth", tags=["auth"])

STATE_PATTERN = r"^[A-Za-z0-9_-]+$"


@router.get("/google/login", response_model=GoogleLoginResponse)
async def google_login(
    state: str | None = Query(default=None, max_length=128, pattern=STATE_PATTERN),
    auth_service: AuthService = Depends(get_auth_service),
) -> GoogleLoginResponse:
    return GoogleLoginResponse(url=auth_service.google_login_url(state))


@router.get("/google/callback", status_code=302, response_class=RedirectResponse)
async def google_callback_redirect(
    code: str | None = Query(default=None, max_length=2048),
    state: str | None = Query(default=None, max_length=128),
    error: str | None = Query(default=None, max_length=64),
) -> RedirectResponse:
    """Google sends the user back here; the frontend callback page checks state and posts the
    code, or shows the error (for example access_denied when consent was refused)."""
    forwarded = {"code": code, "state": state, "error": error}
    params = {key: value for key, value in forwarded.items() if value}
    if not code and not error:
        params["error"] = "missing_code"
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


@router.patch("/me", response_model=UserResponse)
async def update_me(
    body: UserLocaleUpdate,
    user: User = Depends(require_user),
    user_service: UserService = Depends(get_user_service),
) -> UserResponse:
    return UserResponse.model_validate(await user_service.set_locale(user.id, body.locale))


@router.post("/logout", status_code=204)
async def logout(
    user: User = Depends(require_user), auth_service: AuthService = Depends(get_auth_service)
) -> Response:
    await auth_service.logout(user.id)
    return Response(status_code=204)


@demo_router.post("/demo", response_model=TokenPair)
async def demo_login(
    demo_service: DemoLoginService = Depends(get_demo_login_service),
) -> TokenPair:
    """Dev only: sign in as the shared demo account without Google."""
    return await demo_service.sign_in()
