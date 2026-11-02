from __future__ import annotations

from src.core.exceptions import AppException


class QuotaExceeded(AppException):
    def __init__(self, limit: int, used: int) -> None:
        super().__init__(
            "QUOTA_EXCEEDED",
            f"Monthly application limit reached: {used} of {limit} used",
            403,
        )
        self.limit = limit
        self.used = used
