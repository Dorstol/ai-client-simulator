from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import DateTime, Enum, ForeignKey, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from src.core.annotations import PK, CreatedAt, UpdatedAt
from src.core.models import Base, enum_values


class OrderStatus(StrEnum):
    APPLIED = "applied"
    NEGOTIATING = "negotiating"
    AGREED = "agreed"
    IN_PROGRESS = "in_progress"
    DELIVERED = "delivered"
    REVIEWED = "reviewed"
    FAILED = "failed"
    EXPIRED = "expired"


class FailReason(StrEnum):
    LOST_TO_COMPETITOR = "lost_to_competitor"
    STACK_MISMATCH = "stack_mismatch"
    EXPIRED = "expired"


ALLOWED_TRANSITIONS: dict[OrderStatus, set[OrderStatus]] = {
    OrderStatus.APPLIED: {OrderStatus.NEGOTIATING, OrderStatus.FAILED, OrderStatus.EXPIRED},
    OrderStatus.NEGOTIATING: {OrderStatus.AGREED, OrderStatus.FAILED, OrderStatus.EXPIRED},
    OrderStatus.AGREED: {
        OrderStatus.NEGOTIATING,
        OrderStatus.IN_PROGRESS,
        OrderStatus.FAILED,
        OrderStatus.EXPIRED,
    },
    OrderStatus.IN_PROGRESS: {OrderStatus.DELIVERED, OrderStatus.FAILED, OrderStatus.EXPIRED},
    OrderStatus.DELIVERED: {OrderStatus.REVIEWED, OrderStatus.FAILED},
    OrderStatus.REVIEWED: set(),
    OrderStatus.FAILED: set(),
    OrderStatus.EXPIRED: set(),
}

TERMINAL_STATUSES: frozenset[OrderStatus] = frozenset(
    {OrderStatus.REVIEWED, OrderStatus.FAILED, OrderStatus.EXPIRED}
)

ACTIVE_STATUSES: frozenset[OrderStatus] = frozenset(
    {
        OrderStatus.APPLIED,
        OrderStatus.NEGOTIATING,
        OrderStatus.AGREED,
        OrderStatus.IN_PROGRESS,
    }
)


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (UniqueConstraint("user_id", "library_order_id"),)

    id: Mapped[PK]
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    library_order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("library_orders.id"), index=True)
    status: Mapped[OrderStatus] = mapped_column(
        Enum(OrderStatus, name="order_status", values_callable=enum_values),
        default=OrderStatus.APPLIED,
        server_default=OrderStatus.APPLIED.value,
        index=True,
    )
    client_name: Mapped[str]
    title: Mapped[str] = mapped_column(Text)
    brief: Mapped[str] = mapped_column(Text)
    agreed_price_cents: Mapped[int | None]
    agreed_deadline_days: Mapped[int | None]
    agreed_scope: Mapped[str | None] = mapped_column(Text)
    deadline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivered_url: Mapped[str | None]
    repo_url: Mapped[str | None]
    declared_stack: Mapped[list[str] | None] = mapped_column(ARRAY(Text))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    fail_reason: Mapped[FailReason | None] = mapped_column(
        Enum(FailReason, name="fail_reason", values_callable=enum_values)
    )
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[UpdatedAt]
