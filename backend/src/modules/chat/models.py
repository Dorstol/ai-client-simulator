from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import DateTime, Enum, ForeignKey, Index, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from src.core.annotations import PK, CreatedAt
from src.core.models import Base, enum_values


class MessageRole(StrEnum):
    USER = "user"
    CLIENT = "client"
    SYSTEM = "system"


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (
        Index("ix_messages_order_id_deliver_at", "order_id", "deliver_at"),
        UniqueConstraint("order_id", "idempotency_key"),
    )

    id: Mapped[PK]
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orders.id"))
    role: Mapped[MessageRole] = mapped_column(
        Enum(MessageRole, name="message_role", values_callable=enum_values)
    )
    content: Mapped[str] = mapped_column(Text)
    deliver_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Unique: a re-run of the same client_reply job can never store a second reply.
    reply_to_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("messages.id"), unique=True)
    # Lets at-least-once job processors post a given message once; NULL keys never collide.
    idempotency_key: Mapped[str | None]
    created_at: Mapped[CreatedAt]
