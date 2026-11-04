from __future__ import annotations

from enum import StrEnum

from src.core.exceptions import AppException


class CheckerUnavailable(Exception):
    """The delivery checker could not run (infrastructure, not the delivered page): the review
    job fails and retries instead of grading the delivery."""


class BrowserUnavailable(Exception):
    """Playwright or Chromium could not start; no page has been opened yet."""


class UnsafeUrlReason(StrEnum):
    MALFORMED = "malformed"
    SCHEME = "scheme"
    CREDENTIALS = "credentials"
    PORT = "port"
    HOST = "host"
    BLOCKED_NAME = "blocked_name"
    RESOLUTION_FAILED = "resolution_failed"
    NON_PUBLIC_ADDRESS = "non_public_address"


class UnsafeUrl(AppException):
    # The message is deliberately generic: echoing resolver errors or resolved addresses would
    # turn validation into an oracle for probing internal DNS.
    def __init__(self, reason: UnsafeUrlReason = UnsafeUrlReason.MALFORMED) -> None:
        super().__init__(
            "UNSAFE_URL",
            "The URL must be a public http(s) address reachable from the internet",
            422,
        )
        self.reason = reason


class FetchFailed(AppException):
    def __init__(self) -> None:
        super().__init__("DELIVERY_FETCH_FAILED", "The URL could not be fetched", 502)


class ResponseTooLarge(AppException):
    def __init__(self) -> None:
        super().__init__("DELIVERY_RESPONSE_TOO_LARGE", "The response is larger than allowed", 422)


class DeliveryNotAllowed(AppException):
    def __init__(self) -> None:
        super().__init__(
            "DELIVERY_NOT_ALLOWED", "Only an order that is in progress can be delivered", 409
        )


class DeliveryWindowClosed(AppException):
    def __init__(self) -> None:
        super().__init__(
            "DELIVERY_WINDOW_CLOSED", "The deadline and its grace period have passed", 409
        )


class InvalidRepoUrl(AppException):
    def __init__(self) -> None:
        super().__init__(
            "DELIVERY_INVALID_REPO_URL",
            "The repository must be a link like https://github.com/<owner>/<repo>",
            422,
        )


class DeclaredStackInvalid(AppException):
    def __init__(self) -> None:
        super().__init__(
            "DELIVERY_DECLARED_STACK_INVALID",
            "Declare the stack as 1 to 10 comma-separated technologies",
            422,
        )
