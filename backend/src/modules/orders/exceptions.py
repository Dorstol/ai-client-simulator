from __future__ import annotations

from src.core.exceptions import AppException


class OrderNotFound(AppException):
    def __init__(self) -> None:
        super().__init__("ORDER_NOT_FOUND", "Order not found", 404)


class OrderAlreadyTaken(AppException):
    def __init__(self) -> None:
        super().__init__("ORDER_ALREADY_TAKEN", "You already applied to this order", 409)


class ParallelOrderLimitReached(AppException):
    def __init__(self, limit: int) -> None:
        super().__init__(
            "ORDER_PARALLEL_LIMIT_REACHED",
            f"You can work on at most {limit} orders at the same time",
            409,
        )


class ProfileRequired(AppException):
    def __init__(self) -> None:
        super().__init__("ORDER_PROFILE_REQUIRED", "Create a profile before applying", 409)


class LibraryOrderUnavailable(AppException):
    def __init__(self) -> None:
        super().__init__("ORDER_LIBRARY_UNAVAILABLE", "This order is no longer available", 409)


class InvalidOrderTransition(AppException):
    def __init__(self, source: str, target: str) -> None:
        super().__init__(
            "ORDER_INVALID_TRANSITION", f"Cannot move an order from {source} to {target}", 409
        )


class TermsNotAgreed(AppException):
    def __init__(self) -> None:
        super().__init__("ORDER_TERMS_NOT_AGREED", "Agree on price, deadline and scope first", 409)


class FailReasonRequired(AppException):
    def __init__(self) -> None:
        super().__init__("ORDER_FAIL_REASON_REQUIRED", "A failed order needs a fail reason", 422)


class UnfilledPlaceholder(AppException):
    def __init__(self, key: str) -> None:
        super().__init__(
            "ORDER_UNFILLED_PLACEHOLDER", f"Template placeholder '{key}' has no values", 500
        )
