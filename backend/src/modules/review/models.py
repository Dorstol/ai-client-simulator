from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, Enum, ForeignKey, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from src.core.annotations import PK, CreatedAt
from src.core.models import Base, enum_values
from src.modules.orders.models import FailReason


class Review(Base):
    __tablename__ = "reviews"

    id: Mapped[PK]
    # Unique: a re-run of the same review job can never store a second review.
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orders.id"), unique=True)
    total: Mapped[int]
    checklist: Mapped[int]
    communication: Mapped[int]
    deadline: Mapped[int]
    fail_reason: Mapped[FailReason | None] = mapped_column(
        Enum(FailReason, name="fail_reason", values_callable=enum_values, create_type=False)
    )
    strengths: Mapped[list[str]] = mapped_column(JSONB)
    gaps: Mapped[list[str]] = mapped_column(JSONB)
    review_text: Mapped[str] = mapped_column(Text)
    report: Mapped[dict[str, object]] = mapped_column(JSONB)
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[CreatedAt]
