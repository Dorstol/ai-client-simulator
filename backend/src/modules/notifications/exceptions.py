from __future__ import annotations

from src.core.exceptions import AppException


class EmailSendFailed(AppException):
    def __init__(self, reason: str = "The email could not be sent") -> None:
        super().__init__("NOTIFY_EMAIL_SEND_FAILED", reason, 502)
