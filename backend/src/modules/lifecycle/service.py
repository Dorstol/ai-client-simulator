from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta

from beartype import beartype

from src.core.config import settings
from src.modules.chat.service import ChatService
from src.modules.library.service import LibraryService
from src.modules.lifecycle.templates import CHECK_IN, LOST_TO_COMPETITOR, pick
from src.modules.orders.exceptions import InvalidOrderTransition, OrderNotFound
from src.modules.orders.models import FailReason, Order, OrderStatus
from src.modules.orders.service import OrderService
from src.modules.users.service import UserService

logger = logging.getLogger(__name__)

NEGOTIATION_STATUSES = frozenset({OrderStatus.APPLIED, OrderStatus.NEGOTIATING, OrderStatus.AGREED})
LOST_KEY = "lost_to_competitor"
CHECK_IN_KEY = "check_in"
REQUIREMENTS_CHANGE_KEY = "requirements_change"


@beartype
class LifecycleService:
    """Time-driven order events. Every method is safe to repeat (jobs are at-least-once)."""

    def __init__(
        self,
        order_service: OrderService,
        chat_service: ChatService,
        library_service: LibraryService,
        user_service: UserService,
    ) -> None:
        self.order_service = order_service
        self.chat_service = chat_service
        self.library_service = library_service
        self.user_service = user_service

    async def check_patience(self, order_id: uuid.UUID, now: datetime) -> datetime | None:
        """Fail a negotiation the user left silent; returns when to check again otherwise.

        The user has client_patience_hours from their own last message or the client's last
        reply, whichever is later. While the client owes a reply, the order never fails.
        """
        order = await self._find(order_id)
        if order is None:
            return None
        if (
            order.status == OrderStatus.FAILED
            and order.fail_reason == FailReason.LOST_TO_COMPETITOR
        ):
            # A previous run failed the order but may have died before posting the notice.
            await self._post_lost_notice(order, now)
            return None
        if order.status not in NEGOTIATION_STATUSES:
            return None
        patience = timedelta(hours=settings.client_patience_hours)
        activity = [
            order.created_at,
            await self.chat_service.last_user_message_at(order_id),
            await self.chat_service.last_client_message_at(order_id),
        ]
        due = max(moment for moment in activity if moment is not None) + patience
        if now < due:
            return due
        if await self.chat_service.client_owes_reply(order_id):
            # The user wrote last and the reply never came (its job failed): not their fault.
            logger.warning("Client reply still owed, patience postponed order_id=%s", order_id)
            return now + patience
        try:
            await self.order_service.transition(
                order_id,
                OrderStatus.FAILED,
                fail_reason=FailReason.LOST_TO_COMPETITOR,
                expected_from=NEGOTIATION_STATUSES,
            )
        except InvalidOrderTransition:
            logger.warning("Patience expiry lost a status race order_id=%s", order_id)
            return None
        await self._post_lost_notice(order, now)
        return None

    async def post_check_in(self, order_id: uuid.UUID, now: datetime) -> None:
        order = await self._find(order_id)
        if order is None or order.status != OrderStatus.IN_PROGRESS or order.deadline_at is None:
            return
        text = pick(CHECK_IN, await self._locale(order)).format(
            deadline=order.deadline_at.date().isoformat()
        )
        await self.chat_service.post_client_message(
            order_id, text, now=now, idempotency_key=CHECK_IN_KEY
        )

    async def post_requirements_change(self, order_id: uuid.UUID, now: datetime) -> None:
        order = await self._find(order_id)
        if order is None or order.status != OrderStatus.IN_PROGRESS:
            return
        change_request = (await self.library_service.get(order.library_order_id)).change_request
        if not change_request:
            return
        await self.chat_service.post_client_message(
            order_id, change_request, now=now, idempotency_key=REQUIREMENTS_CHANGE_KEY
        )

    async def expire_if_overdue(self, order_id: uuid.UUID) -> None:
        order = await self._find(order_id)
        if order is None or order.status != OrderStatus.IN_PROGRESS:
            return
        try:
            await self.order_service.transition(
                order_id,
                OrderStatus.EXPIRED,
                fail_reason=FailReason.EXPIRED,
                expected_from={OrderStatus.IN_PROGRESS},
            )
        except InvalidOrderTransition:
            logger.warning("Order expiry lost a status race order_id=%s", order_id)

    async def _post_lost_notice(self, order: Order, now: datetime) -> None:
        await self.chat_service.post_system_message(
            order.id,
            pick(LOST_TO_COMPETITOR, await self._locale(order)),
            now=now,
            idempotency_key=LOST_KEY,
        )

    async def _find(self, order_id: uuid.UUID) -> Order | None:
        try:
            return await self.order_service.get_by_id(order_id)
        except OrderNotFound:
            logger.warning("Lifecycle job for a missing order order_id=%s", order_id)
            return None

    async def _locale(self, order: Order) -> str | None:
        user = await self.user_service.get(order.user_id)
        return user.locale if user is not None else None
