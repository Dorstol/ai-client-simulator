from __future__ import annotations

import uuid

from sqlalchemy import ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column

from src.core.annotations import PK, CreatedAt, UpdatedAt
from src.core.models import Base


class PortfolioCase(Base):
    __tablename__ = "portfolio_cases"

    id: Mapped[PK]
    # Unique: a re-run of the case job can never store a second case for the order.
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orders.id"), unique=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    title: Mapped[str] = mapped_column(Text)
    brief_summary: Mapped[str] = mapped_column(Text)
    agreed_price_cents: Mapped[int | None]
    url: Mapped[str]
    total: Mapped[int]
    checklist: Mapped[int]
    communication: Mapped[int]
    deadline: Mapped[int]
    review_text: Mapped[str] = mapped_column(Text)
    is_public: Mapped[bool] = mapped_column(default=False, server_default="false")
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[UpdatedAt]


class PortfolioProfile(Base):
    __tablename__ = "portfolio_profiles"

    id: Mapped[PK]
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), unique=True)
    slug: Mapped[str] = mapped_column(unique=True)
    is_public: Mapped[bool] = mapped_column(default=False, server_default="false")
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[UpdatedAt]
