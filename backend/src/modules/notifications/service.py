from __future__ import annotations

import logging
import uuid

from beartype import beartype
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import settings
from src.modules.notifications.email_sender import EmailSender
from src.modules.notifications.models import NotificationKind
from src.modules.notifications.repository import NotificationRepository
from src.modules.notifications.templates import render, resolve_locale
from src.modules.orders.service import OrderService
from src.modules.profiles.service import ProfileService
from src.modules.users.service import UserService

logger = logging.getLogger(__name__)

DEADLINE_FORMAT = "%Y-%m-%d %H:%M UTC"


@beartype
class NotificationService:
    def __init__(
        self,
        session: AsyncSession,
        repository: NotificationRepository,
        user_service: UserService,
        profile_service: ProfileService,
        order_service: OrderService,
        email_sender: EmailSender,
    ) -> None:
        self.session = session
        self.repository = repository
        self.user_service = user_service
        self.profile_service = profile_service
        self.order_service = order_service
        self.email_sender = email_sender

    async def notify(
        self, user_id: uuid.UUID, kind: NotificationKind, order_id: uuid.UUID, *, dedupe_key: str
    ) -> bool:
        """Email the user at most once per dedupe_key; returns whether this call sent it.

        The claim is committed before sending, so a crash between claim and send loses that one
        email, which is accepted: it can never be duplicated. A send error releases the claim and
        propagates so the job retries.
        """
        user = await self.user_service.get(user_id)
        profile = await self.profile_service.get(user_id)
        if user is None or profile is None or not profile.email_notifications:
            return False
        order = await self.order_service.get_by_id(order_id)
        locale = resolve_locale(user.locale)
        subject, body = render(
            kind,
            locale,
            client_name=order.client_name,
            link=f"{settings.frontend_url}/{locale}/orders/{order_id}",
            deadline=order.deadline_at.strftime(DEADLINE_FORMAT) if order.deadline_at else "-",
        )
        if not await self.repository.claim(user_id, order_id, kind, dedupe_key):
            return False
        await self.session.commit()
        try:
            await self.email_sender.send(user.email, subject, body)
        except Exception:
            await self.repository.release(dedupe_key)
            await self.session.commit()
            raise
        logger.info("Notification sent kind=%s order_id=%s", kind, order_id)
        return True
