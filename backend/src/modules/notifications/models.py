from __future__ import annotations

import uuid
from enum import StrEnum

from sqlalchemy import Enum, ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column

from src.core.annotations import PK, CreatedAt
from src.core.models import Base, enum_values


class NotificationKind(StrEnum):
    CLIENT_MESSAGE = "client_message"
    DEADLINE_REMINDER = "deadline_reminder"


class Notification(Base):
    """Claim row: its existence means the email for `dedupe_key` was taken by one sender."""

    __tablename__ = "notifications"

    id: Mapped[PK]
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orders.id"), index=True)
    kind: Mapped[NotificationKind] = mapped_column(
        Enum(NotificationKind, name="notification_kind", values_callable=enum_values)
    )
    dedupe_key: Mapped[str] = mapped_column(Text, unique=True)
    created_at: Mapped[CreatedAt]
