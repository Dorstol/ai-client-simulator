from __future__ import annotations

import uuid
from enum import StrEnum

from sqlalchemy import Enum, ForeignKey, Text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from src.core.annotations import PK, CreatedAt, UpdatedAt
from src.core.models import Base


def enum_values(enum_cls: type[StrEnum]) -> list[str]:
    return [member.value for member in enum_cls]


class Grade(StrEnum):
    JUNIOR = "junior"
    JUNIOR_PLUS = "junior_plus"


class Specialty(StrEnum):
    WEB_DEVELOPER = "web_developer"


class Profile(Base):
    __tablename__ = "profiles"

    id: Mapped[PK]
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True
    )
    grade: Mapped[Grade] = mapped_column(Enum(Grade, name="grade", values_callable=enum_values))
    specialty: Mapped[Specialty] = mapped_column(
        Enum(Specialty, name="specialty", values_callable=enum_values)
    )
    stacks: Mapped[list[str]] = mapped_column(ARRAY(Text))
    bio: Mapped[str] = mapped_column(Text, default="", server_default="")
    email_notifications: Mapped[bool] = mapped_column(default=True, server_default="true")
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[UpdatedAt]
