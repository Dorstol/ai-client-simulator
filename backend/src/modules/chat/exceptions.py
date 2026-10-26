from __future__ import annotations

from src.core.exceptions import AppException


class MessageInvalid(AppException):
    def __init__(self, max_chars: int) -> None:
        super().__init__(
            "CHAT_MESSAGE_INVALID", f"A message must contain 1 to {max_chars} characters", 422
        )


class ChatClosed(AppException):
    def __init__(self) -> None:
        super().__init__("CHAT_CLOSED", "The chat for this order is closed", 409)


class ChatLimitReached(AppException):
    def __init__(self, limit: int) -> None:
        super().__init__(
            "CHAT_LIMIT_REACHED", f"You can send at most {limit} messages per order", 409
        )
