from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column

from src.core.annotations import PK, CreatedAt, UpdatedAt
from src.core.models import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[PK]
    email: Mapped[str] = mapped_column(unique=True)
    name: Mapped[str]
    picture: Mapped[str | None]
    google_id: Mapped[str] = mapped_column(unique=True)
    locale: Mapped[str] = mapped_column(default="en", server_default="en")
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[UpdatedAt]


class UserToken(Base):
    __tablename__ = "user_tokens"

    id: Mapped[PK]
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    access_token: Mapped[str] = mapped_column(Text, unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    refresh_token: Mapped[str] = mapped_column(Text, unique=True)
    refresh_token_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[UpdatedAt]
