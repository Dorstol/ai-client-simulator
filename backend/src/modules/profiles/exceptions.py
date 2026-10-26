from __future__ import annotations

from src.core.exceptions import AppException


class ProfileInvalid(AppException):
    def __init__(self, message: str = "Profile data is invalid") -> None:
        super().__init__("PROFILE_INVALID", message, 422)


class ProfileNotFound(AppException):
    def __init__(self) -> None:
        super().__init__("PROFILE_NOT_FOUND", "Profile has not been created yet", 404)
