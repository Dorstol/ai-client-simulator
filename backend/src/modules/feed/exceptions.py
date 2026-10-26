from __future__ import annotations

from src.core.exceptions import AppException


class FeedProfileRequired(AppException):
    def __init__(self) -> None:
        super().__init__("FEED_PROFILE_REQUIRED", "Create a profile to see the feed", 409)
