from __future__ import annotations

import logging
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from src.core.jobs.models import Job
from src.core.jobs.processors import BaseProcessor, NextJob, ProcessorResult, register_processor
from src.modules.chat.dependencies import build_chat_service
from src.modules.chat.models import MessageRole
from src.modules.chat.service import NOTIFY_CLIENT_MESSAGE_JOB, OPEN_STATUSES
from src.modules.notifications.dependencies import build_notification_service
from src.modules.notifications.email_sender import EmailSender
from src.modules.notifications.models import NotificationKind
from src.modules.notifications.schemas import DeadlineReminderJobInput, NotifyClientMessageJobInput
from src.modules.orders.exceptions import OrderNotFound
from src.modules.orders.models import OrderStatus
from src.modules.orders.service import DEADLINE_REMINDER_JOB

logger = logging.getLogger(__name__)


@register_processor(NOTIFY_CLIENT_MESSAGE_JOB)
class NotifyClientMessageProcessor(BaseProcessor):
    """Idempotent: the claim keyed notify_msg:<message id> allows one email per message."""

    def __init__(self, session: AsyncSession, email_sender: EmailSender | None = None) -> None:
        super().__init__(session)
        self.email_sender = email_sender

    async def process(self, job: Job) -> ProcessorResult:
        data = NotifyClientMessageJobInput.model_validate(job.input_data)
        chat_service = await build_chat_service(self.session)
        message = await chat_service.get_message(data.message_id)
        if (
            message is None
            or message.order_id != data.order_id
            or message.role != MessageRole.CLIENT
        ):
            return ProcessorResult(result_data={"skipped": True})
        try:
            order = await chat_service.order_service.get_by_id(data.order_id)
        except OrderNotFound:
            logger.warning("Notification for a missing order order_id=%s", data.order_id)
            return ProcessorResult(result_data={"skipped": True})
        if order.status not in OPEN_STATUSES:
            return ProcessorResult(result_data={"skipped": True})
        if message.deliver_at > datetime.now(UTC):
            # Worker and processor clocks can disagree; never mail before the message is visible.
            return ProcessorResult(
                next_jobs=[
                    NextJob(
                        type=NOTIFY_CLIENT_MESSAGE_JOB,
                        input_data={
                            "message_id": str(message.id),
                            "order_id": str(message.order_id),
                        },
                        run_at=message.deliver_at,
                        dedupe_key=f"notify_msg:{message.id}:{message.deliver_at.isoformat()}",
                    )
                ]
            )
        service = await build_notification_service(
            self.session, chat_service, email_sender=self.email_sender
        )
        sent = await service.notify(
            order.user_id,
            NotificationKind.CLIENT_MESSAGE,
            order.id,
            dedupe_key=f"notify_msg:{message.id}",
        )
        return ProcessorResult(result_data={"sent": sent})


@register_processor(DEADLINE_REMINDER_JOB)
class DeadlineReminderProcessor(BaseProcessor):
    """Idempotent: the claim keyed deadline_reminder:<order id> allows one email per order."""

    def __init__(self, session: AsyncSession, email_sender: EmailSender | None = None) -> None:
        super().__init__(session)
        self.email_sender = email_sender

    async def process(self, job: Job) -> ProcessorResult:
        data = DeadlineReminderJobInput.model_validate(job.input_data)
        chat_service = await build_chat_service(self.session)
        try:
            order = await chat_service.order_service.get_by_id(data.order_id)
        except OrderNotFound:
            logger.warning("Reminder for a missing order order_id=%s", data.order_id)
            return ProcessorResult(result_data={"skipped": True})
        if order.status != OrderStatus.IN_PROGRESS:
            return ProcessorResult(result_data={"skipped": True})
        service = await build_notification_service(
            self.session, chat_service, email_sender=self.email_sender
        )
        sent = await service.notify(
            order.user_id,
            NotificationKind.DEADLINE_REMINDER,
            order.id,
            dedupe_key=f"deadline_reminder:{order.id}",
        )
        return ProcessorResult(result_data={"sent": sent})
