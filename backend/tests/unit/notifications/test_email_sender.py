from __future__ import annotations

from email.message import EmailMessage

import aiosmtplib
import pytest
from src.modules.notifications.email_sender import LogEmailSender, SmtpEmailSender
from src.modules.notifications.exceptions import EmailSendFailed


class FakeSmtp:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.calls: list[tuple[EmailMessage, dict[str, object]]] = []

    async def __call__(self, message: EmailMessage, **kwargs: object) -> object:
        if self.error is not None:
            raise self.error
        self.calls.append((message, kwargs))
        return None


def make_sender(fake: FakeSmtp) -> SmtpEmailSender:
    return SmtpEmailSender(
        host="smtp.test",
        port=587,
        username="user",
        password="pw",
        sender="noreply@freelance.test",
        start_tls=True,
        send=fake,
    )


async def test_smtp_sender_builds_message_and_connects_with_settings() -> None:
    fake = FakeSmtp()

    await make_sender(fake).send("ada@example.com", "Subject", "Body text")

    [(message, kwargs)] = fake.calls
    assert message["To"] == "ada@example.com"
    assert message["From"] == "noreply@freelance.test"
    assert message["Subject"] == "Subject"
    assert message.get_content().strip() == "Body text"
    assert kwargs == {
        "hostname": "smtp.test",
        "port": 587,
        "username": "user",
        "password": "pw",
        "start_tls": True,
    }


async def test_smtp_sender_omits_credentials_when_unset() -> None:
    fake = FakeSmtp()
    sender = SmtpEmailSender(
        host="h", port=25, username="", password="", sender="a@b.c", start_tls=False, send=fake
    )

    await sender.send("ada@example.com", "S", "B")

    assert "username" not in fake.calls[0][1]
    assert "password" not in fake.calls[0][1]


@pytest.mark.parametrize("error", [aiosmtplib.SMTPException("boom"), OSError("down")])
async def test_smtp_sender_wraps_errors_in_email_send_failed(error: Exception) -> None:
    with pytest.raises(EmailSendFailed):
        await make_sender(FakeSmtp(error)).send("ada@example.com", "S", "B")


async def test_log_sender_never_logs_full_address_or_body(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level("DEBUG")

    await LogEmailSender().send("ada.secret@example.com", "Subject", "private body text")

    assert "example.com" in caplog.text
    assert "ada.secret" not in caplog.text
    assert "private body text" not in caplog.text
