from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from email.message import EmailMessage

import aiosmtplib
from beartype import beartype

from src.core.config import settings
from src.modules.notifications.exceptions import EmailSendFailed

logger = logging.getLogger(__name__)

SmtpSend = Callable[..., Awaitable[object]]


class EmailSender(ABC):
    @abstractmethod
    async def send(self, to: str, subject: str, body: str) -> None: ...


@beartype
class SmtpEmailSender(EmailSender):
    def __init__(
        self,
        *,
        host: str,
        port: int,
        username: str,
        password: str,
        sender: str,
        start_tls: bool,
        send: SmtpSend = aiosmtplib.send,
    ) -> None:
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.sender = sender
        self.start_tls = start_tls
        self._send = send

    async def send(self, to: str, subject: str, body: str) -> None:
        message = EmailMessage()
        message["From"] = self.sender
        message["To"] = to
        message["Subject"] = subject
        message.set_content(body)
        options: dict[str, object] = {
            "hostname": self.host,
            "port": self.port,
            "start_tls": self.start_tls,
        }
        if self.username:
            options["username"] = self.username
            options["password"] = self.password
        try:
            await self._send(message, **options)
        except (aiosmtplib.SMTPException, OSError) as error:
            # The class name is enough to debug; the message may echo the recipient address.
            raise EmailSendFailed(f"SMTP delivery failed: {type(error).__name__}") from error


@beartype
class LogEmailSender(EmailSender):
    """Stand-in when EMAIL_ENABLED is false; logs the recipient domain only."""

    async def send(self, to: str, subject: str, body: str) -> None:
        domain = to.rpartition("@")[2]
        logger.info("Email disabled, not sent recipient_domain=%s subject=%s", domain, subject)


def get_email_sender() -> EmailSender:
    if not settings.email_enabled:
        return LogEmailSender()
    return SmtpEmailSender(
        host=settings.smtp_host,
        port=settings.smtp_port,
        username=settings.smtp_user,
        password=settings.smtp_password,
        sender=settings.smtp_from,
        start_tls=settings.smtp_use_tls,
    )
