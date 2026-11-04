from __future__ import annotations

from src.core.exceptions import AppException


class RefreshInvalid(AppException):
    def __init__(self) -> None:
        super().__init__("REFRESH_INVALID", "Refresh token is invalid or expired", 401)


class AccessTokenInvalid(AppException):
    def __init__(self) -> None:
        super().__init__("TOKEN_INVALID", "Access token is missing, invalid or revoked", 401)


class GoogleAuthFailed(AppException):
    def __init__(self) -> None:
        super().__init__("GOOGLE_AUTH_FAILED", "Google rejected the authorization code", 400)


class GoogleEmailUnverified(AppException):
    def __init__(self) -> None:
        super().__init__(
            "GOOGLE_EMAIL_UNVERIFIED", "Verify the email address of your Google account first", 403
        )


class GoogleAccountConflict(AppException):
    def __init__(self) -> None:
        super().__init__(
            "GOOGLE_ACCOUNT_CONFLICT",
            "This email is already linked to a different Google account",
            409,
        )
