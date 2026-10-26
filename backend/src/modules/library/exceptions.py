from __future__ import annotations

from src.core.exceptions import AppException


class LibraryValidationError(AppException):
    def __init__(self, message: str) -> None:
        super().__init__("LIBRARY_VALIDATION_ERROR", message, 422)


class LibraryEmptySync(AppException):
    def __init__(self, path: str) -> None:
        super().__init__(
            "LIBRARY_EMPTY_SYNC",
            f"No library entries found in {path}; refusing to deactivate all active orders "
            "(pass --allow-empty to confirm)",
            422,
        )


class LibraryOrderNotFound(AppException):
    def __init__(self) -> None:
        super().__init__("LIBRARY_ORDER_NOT_FOUND", "Library order not found", 404)
