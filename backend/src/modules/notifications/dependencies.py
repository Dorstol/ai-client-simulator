from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.chat.service import ChatService
from src.modules.notifications.email_sender import EmailSender, get_email_sender
from src.modules.notifications.repository import NotificationRepository
from src.modules.notifications.service import NotificationService
from src.modules.profiles.dependencies import get_profile_service
from src.modules.users.dependencies import get_user_service


async def build_notification_service(
    session: AsyncSession, chat_service: ChatService, *, email_sender: EmailSender | None = None
) -> NotificationService:
    """Wire NotificationService outside a request (job processors) through the same providers."""
    return NotificationService(
        session,
        NotificationRepository(session),
        await get_user_service(session),
        await get_profile_service(session),
        chat_service.order_service,
        email_sender or get_email_sender(),
    )
