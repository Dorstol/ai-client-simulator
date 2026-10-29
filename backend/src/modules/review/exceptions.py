from __future__ import annotations

from src.core.exceptions import AppException


class ReviewNotAllowed(AppException):
    def __init__(self) -> None:
        super().__init__("REVIEW_NOT_ALLOWED", "Only a delivered order can be reviewed", 409)


class ReviewOutputInvalid(AppException):
    # Raised inside the job processor so the job retries with backoff instead of storing a
    # partial review.
    def __init__(self) -> None:
        super().__init__("REVIEW_OUTPUT_INVALID", "The review model returned unusable output", 502)


class ReviewNotFound(AppException):
    def __init__(self) -> None:
        super().__init__("REVIEW_NOT_FOUND", "No review exists for this order", 404)
