from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta

from beartype import beartype
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import settings
from src.core.jobs.service import JobService
from src.core.llm import get_llm_client
from src.core.text import without_nul
from src.modules.chat.client_agent import ClientAgent
from src.modules.chat.exceptions import ChatClosed, ChatLimitReached, MessageInvalid
from src.modules.chat.models import Message, MessageRole
from src.modules.chat.repository import ChatRepository
from src.modules.chat.schemas import AgreedTerms
from src.modules.library.service import LibraryService
from src.modules.orders.exceptions import InvalidOrderTransition
from src.modules.orders.models import OrderStatus
from src.modules.orders.service import OrderService

logger = logging.getLogger(__name__)

MAX_CHAT_MESSAGES = settings.max_chat_messages
MAX_MESSAGE_CHARS = 1500
# Messages sent to the model per reply (plus the opening message); the agent also caps characters.
MAX_HISTORY_MESSAGES = 40
CLIENT_REPLY_JOB = "client_reply"
NOTIFY_CLIENT_MESSAGE_JOB = "notify_client_message"
APPLY_AGREED_TERMS_JOB = "apply_agreed_terms"
OPEN_STATUSES = frozenset(
    {OrderStatus.APPLIED, OrderStatus.NEGOTIATING, OrderStatus.AGREED, OrderStatus.IN_PROGRESS}
)


@beartype
class ChatService:
    def __init__(
        self,
        session: AsyncSession,
        repository: ChatRepository,
        order_service: OrderService,
        library_service: LibraryService,
        job_service: JobService,
        *,
        agent: ClientAgent | None = None,
    ) -> None:
        self.session = session
        self.repository = repository
        self.order_service = order_service
        self.library_service = library_service
        self.job_service = job_service
        self._agent = agent

    @property
    def agent(self) -> ClientAgent:
        # Lazy: request handlers never call the LLM, so they should not build a client.
        if self._agent is None:
            self._agent = ClientAgent(get_llm_client())
        return self._agent

    async def send_user_message(
        self, order_id: uuid.UUID, user_id: uuid.UUID, text: str, *, now: datetime
    ) -> Message:
        content = without_nul(text).strip()
        if not 1 <= len(content) <= MAX_MESSAGE_CHARS:
            raise MessageInvalid(MAX_MESSAGE_CHARS)
        order = await self.order_service.get(order_id, user_id)
        if order.status not in OPEN_STATUSES:
            raise ChatClosed()
        await self.repository.acquire_order_lock(order_id)
        if await self.repository.count_by_role(order_id, MessageRole.USER) >= MAX_CHAT_MESSAGES:
            raise ChatLimitReached(MAX_CHAT_MESSAGES)
        message = await self.repository.create(
            order_id=order_id,
            role=MessageRole.USER,
            content=content,
            deliver_at=now,
            created_at=now,
        )
        await self.job_service.enqueue(
            CLIENT_REPLY_JOB,
            {
                "order_id": str(order_id),
                "user_message_id": str(message.id),
                "user_id": str(user_id),
            },
            run_at=now,
            dedupe_key=f"client_reply:{message.id}",
            commit=False,
        )
        if order.status == OrderStatus.APPLIED:
            await self._open_negotiation(order_id, user_id)
        else:
            await self.session.commit()
        return message

    async def visible_messages(
        self, order_id: uuid.UUID, user_id: uuid.UUID, *, now: datetime
    ) -> list[Message]:
        await self.order_service.get(order_id, user_id)
        return await self.repository.list_visible(order_id, now)

    async def post_client_message(
        self,
        order_id: uuid.UUID,
        text: str,
        *,
        now: datetime,
        delay_seconds: int = 0,
        idempotency_key: str | None = None,
    ) -> Message:
        if idempotency_key is not None:
            existing = await self.repository.find_by_key(order_id, idempotency_key)
            if existing is not None:
                return existing
        deliver_at = await self._client_deliver_at(
            order_id, now + timedelta(seconds=max(delay_seconds, 0))
        )
        message = await self._create(
            order_id, MessageRole.CLIENT, text, deliver_at, now, idempotency_key
        )
        if message is None:
            # A concurrent run stored it first; its transaction owns the notification.
            return await self._existing(order_id, idempotency_key)
        await self._enqueue_notification(message)
        await self.session.commit()
        return message

    async def post_system_message(
        self, order_id: uuid.UUID, text: str, *, now: datetime, idempotency_key: str | None = None
    ) -> Message:
        if idempotency_key is not None:
            existing = await self.repository.find_by_key(order_id, idempotency_key)
            if existing is not None:
                return existing
        message = await self._create(order_id, MessageRole.SYSTEM, text, now, now, idempotency_key)
        if message is None:
            return await self._existing(order_id, idempotency_key)
        await self.session.commit()
        return message

    async def last_user_message_at(self, order_id: uuid.UUID) -> datetime | None:
        return await self.repository.last_created_at(order_id, MessageRole.USER)

    async def last_client_message_at(self, order_id: uuid.UUID) -> datetime | None:
        """When the latest client message is (or will be) visible to the user."""
        return await self.repository.latest_deliver_at(order_id, MessageRole.CLIENT)

    async def client_owes_reply(self, order_id: uuid.UUID) -> bool:
        return await self.repository.awaits_client_reply(order_id)

    async def _create(
        self,
        order_id: uuid.UUID,
        role: MessageRole,
        text: str,
        deliver_at: datetime,
        created_at: datetime,
        idempotency_key: str | None,
    ) -> Message | None:
        content = without_nul(text).strip()
        if idempotency_key is None:
            return await self.repository.create(
                order_id=order_id,
                role=role,
                content=content,
                deliver_at=deliver_at,
                created_at=created_at,
            )
        return await self.repository.create_keyed(
            order_id=order_id,
            role=role,
            content=content,
            deliver_at=deliver_at,
            created_at=created_at,
            idempotency_key=idempotency_key,
        )

    async def _existing(self, order_id: uuid.UUID, idempotency_key: str | None) -> Message:
        assert idempotency_key is not None
        existing = await self.repository.find_by_key(order_id, idempotency_key)
        assert existing is not None
        return existing

    async def get_message(self, message_id: uuid.UUID) -> Message | None:
        return await self.repository.get(message_id)

    async def transcript(self, order_id: uuid.UUID) -> list[Message]:
        return await self.repository.list_all(order_id)

    async def generate_client_reply(
        self,
        order_id: uuid.UUID,
        user_message_id: uuid.UUID,
        user_id: uuid.UUID,
        *,
        now: datetime,
    ) -> Message | None:
        """Answer one user message as the client; idempotent per user message."""
        trigger = await self.repository.get(user_message_id)
        if trigger is None or trigger.order_id != order_id or trigger.role != MessageRole.USER:
            logger.warning(
                "No user message to reply to order_id=%s message_id=%s", order_id, user_message_id
            )
            return None
        existing = await self.repository.find_reply(trigger.id)
        if existing is not None:
            return existing
        order = await self.order_service.get(order_id, user_id)
        if order.status not in OPEN_STATUSES:
            return None
        if await self.repository.has_later_user_message(trigger):
            # The newer message's job answers with the full history, like a client replying to
            # a burst of messages at once; this also saves an LLM call.
            return None
        library_order = await self.library_service.get(order.library_order_id)
        history = await self.repository.history_until(trigger, limit=MAX_HISTORY_MESSAGES)
        # Reads only: end the transaction so the connection is not idle in transaction during the
        # LLM call. Sessions use expire_on_commit=False, so the loaded objects stay usable; the
        # reply, its notification and the terms job are still written in one transaction below.
        await self.session.commit()
        reply = await self.agent.reply(order, library_order, history)
        deliver_at = await self._client_deliver_at(
            order_id, now + timedelta(seconds=reply.delay_seconds)
        )
        message = await self.repository.create_reply(
            order_id=order_id,
            reply_to_id=trigger.id,
            content=reply.text,
            deliver_at=deliver_at,
            created_at=now,
        )
        if message is None:
            # A concurrent run stored the reply first; its transaction owns the side effects.
            return await self.repository.find_reply(trigger.id)
        await self._enqueue_notification(message)
        if reply.agreed_terms is not None:
            # The deal lands on the order when the client's message saying so becomes visible.
            await self.job_service.enqueue(
                APPLY_AGREED_TERMS_JOB,
                {
                    "order_id": str(order_id),
                    "user_id": str(order.user_id),
                    "message_id": str(message.id),
                    "terms": reply.agreed_terms.model_dump(mode="json"),
                },
                run_at=message.deliver_at,
                dedupe_key=f"terms:{message.id}",
                commit=False,
            )
        await self.session.commit()
        return message

    async def apply_agreed_terms(
        self, order_id: uuid.UUID, user_id: uuid.UUID, terms: AgreedTerms
    ) -> bool:
        """Record terms the client agreed to; False when the order has moved on meanwhile."""
        try:
            await self.order_service.record_terms(
                order_id,
                user_id,
                price_cents=terms.price_cents,
                deadline_days=terms.deadline_days,
                scope=terms.scope,
            )
        except InvalidOrderTransition:
            logger.warning("Agreed terms ignored, order status changed order_id=%s", order_id)
            await self.session.commit()
            return False
        return True

    async def _open_negotiation(self, order_id: uuid.UUID, user_id: uuid.UUID) -> None:
        try:
            await self.order_service.transition(order_id, OrderStatus.NEGOTIATING)
        except InvalidOrderTransition:
            # Lost a race: another request already opened negotiation, or the order closed.
            current = await self.order_service.get(order_id, user_id)
            if current.status not in OPEN_STATUSES:
                await self.session.rollback()
                raise ChatClosed() from None
            await self.session.commit()

    async def _client_deliver_at(self, order_id: uuid.UUID, earliest: datetime) -> datetime:
        # A client message never overtakes an earlier one that is still pending delivery.
        latest = await self.repository.latest_deliver_at(order_id, MessageRole.CLIENT)
        return earliest if latest is None or latest <= earliest else latest

    async def _enqueue_notification(self, message: Message) -> None:
        await self.job_service.enqueue(
            NOTIFY_CLIENT_MESSAGE_JOB,
            {"message_id": str(message.id), "order_id": str(message.order_id)},
            run_at=message.deliver_at,
            dedupe_key=f"notify_msg:{message.id}",
            commit=False,
        )
