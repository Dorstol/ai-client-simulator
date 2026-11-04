from __future__ import annotations

import hashlib
import uuid
from datetime import datetime

from beartype import beartype
from sqlalchemy import exists, func, or_, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.chat.models import Message, MessageRole

CHRONOLOGICAL = (Message.created_at, Message.id)
DELIVERY_ORDER = (Message.deliver_at, Message.created_at, Message.id)


def _lock_key(order_id: uuid.UUID) -> int:
    # Namespaced so it cannot coincide with the per-user lock that orders takes on raw ids.
    digest = hashlib.sha256(b"chat:" + order_id.bytes).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


@beartype
class ChatRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def acquire_order_lock(self, order_id: uuid.UUID) -> None:
        # Transaction-scoped; serializes the per-order message cap check.
        await self.session.execute(
            text("SELECT pg_advisory_xact_lock(:key)"), {"key": _lock_key(order_id)}
        )

    async def create(
        self,
        *,
        order_id: uuid.UUID,
        role: MessageRole,
        content: str,
        deliver_at: datetime,
        created_at: datetime,
    ) -> Message:
        message = Message(
            order_id=order_id,
            role=role,
            content=content,
            deliver_at=deliver_at,
            created_at=created_at,
        )
        self.session.add(message)
        await self.session.flush()
        return message

    async def create_keyed(
        self,
        *,
        order_id: uuid.UUID,
        role: MessageRole,
        content: str,
        deliver_at: datetime,
        created_at: datetime,
        idempotency_key: str,
    ) -> Message | None:
        """Insert a message; returns None when the (order, key) message already exists."""
        statement = (
            insert(Message)
            .values(
                order_id=order_id,
                role=role,
                content=content,
                deliver_at=deliver_at,
                idempotency_key=idempotency_key,
                created_at=created_at,
            )
            .on_conflict_do_nothing(index_elements=[Message.order_id, Message.idempotency_key])
            .returning(Message)
            .execution_options(populate_existing=True)
        )
        message = (await self.session.scalars(statement)).one_or_none()
        await self.session.flush()
        return message

    async def find_by_key(self, order_id: uuid.UUID, idempotency_key: str) -> Message | None:
        statement = select(Message).where(
            Message.order_id == order_id, Message.idempotency_key == idempotency_key
        )
        return await self.session.scalar(statement.execution_options(populate_existing=True))

    async def last_created_at(self, order_id: uuid.UUID, role: MessageRole) -> datetime | None:
        statement = select(func.max(Message.created_at)).where(
            Message.order_id == order_id, Message.role == role
        )
        return await self.session.scalar(statement)

    async def create_reply(
        self,
        *,
        order_id: uuid.UUID,
        reply_to_id: uuid.UUID,
        content: str,
        deliver_at: datetime,
        created_at: datetime,
    ) -> Message | None:
        """Insert a client reply; returns None when a reply to that message already exists."""
        statement = (
            insert(Message)
            .values(
                order_id=order_id,
                role=MessageRole.CLIENT,
                content=content,
                deliver_at=deliver_at,
                reply_to_id=reply_to_id,
                created_at=created_at,
            )
            .on_conflict_do_nothing(index_elements=[Message.reply_to_id])
            .returning(Message)
            .execution_options(populate_existing=True)
        )
        message = (await self.session.scalars(statement)).one_or_none()
        await self.session.flush()
        return message

    async def get(self, message_id: uuid.UUID) -> Message | None:
        return await self.session.get(Message, message_id)

    async def find_reply(self, message_id: uuid.UUID) -> Message | None:
        return await self.session.scalar(select(Message).where(Message.reply_to_id == message_id))

    async def count_by_role(self, order_id: uuid.UUID, role: MessageRole) -> int:
        statement = (
            select(func.count())
            .select_from(Message)
            .where(Message.order_id == order_id, Message.role == role)
        )
        return int(await self.session.scalar(statement) or 0)

    async def latest_deliver_at(self, order_id: uuid.UUID, role: MessageRole) -> datetime | None:
        statement = select(func.max(Message.deliver_at)).where(
            Message.order_id == order_id, Message.role == role
        )
        return await self.session.scalar(statement)

    async def awaits_client_reply(self, order_id: uuid.UUID) -> bool:
        """True when the latest user message has no client message after it."""
        latest_user = (
            select(Message.created_at)
            .where(Message.order_id == order_id, Message.role == MessageRole.USER)
            .order_by(Message.created_at.desc())
            .limit(1)
            .scalar_subquery()
        )
        answered = exists().where(
            Message.order_id == order_id,
            Message.role == MessageRole.CLIENT,
            Message.created_at > latest_user,
        )
        statement = select(latest_user.is_not(None) & ~answered)
        return bool(await self.session.scalar(statement))

    async def has_later_user_message(self, message: Message) -> bool:
        statement = select(
            exists().where(
                Message.order_id == message.order_id,
                Message.role == MessageRole.USER,
                Message.created_at > message.created_at,
            )
        )
        return bool(await self.session.scalar(statement))

    async def history_until(self, message: Message, *, limit: int) -> list[Message]:
        """The order's first message plus the newest `limit` messages up to this one, oldest
        first."""
        until = (
            Message.order_id == message.order_id,
            or_(Message.created_at < message.created_at, Message.id == message.id),
        )
        newest = select(Message).where(*until).order_by(*(c.desc() for c in CHRONOLOGICAL))
        recent = list((await self.session.scalars(newest.limit(limit))).all())
        first = await self.session.scalar(select(Message).where(*until).order_by(*CHRONOLOGICAL))
        if first is not None and all(m.id != first.id for m in recent):
            recent.append(first)
        return recent[::-1]

    async def list_visible(self, order_id: uuid.UUID, now: datetime) -> list[Message]:
        statement = (
            select(Message)
            .where(Message.order_id == order_id, Message.deliver_at <= now)
            .order_by(*DELIVERY_ORDER)
        )
        return list((await self.session.scalars(statement)).all())

    async def list_all(self, order_id: uuid.UUID) -> list[Message]:
        statement = select(Message).where(Message.order_id == order_id).order_by(*DELIVERY_ORDER)
        return list((await self.session.scalars(statement)).all())
