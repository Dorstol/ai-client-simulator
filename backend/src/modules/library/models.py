from __future__ import annotations

from enum import StrEnum

from sqlalchemy import Enum, Text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from src.core.annotations import PK, CreatedAt, UpdatedAt
from src.core.models import Base, enum_values


class Difficulty(StrEnum):
    EASY = "easy"
    MEDIUM = "medium"


class Persona(StrEnum):
    POLITE = "polite"
    RUSHED = "rushed"
    INDECISIVE = "indecisive"
    CHANGES_REQUIREMENTS = "changes_requirements"
    HAGGLER = "haggler"


class LibraryOrder(Base):
    __tablename__ = "library_orders"

    id: Mapped[PK]
    slug: Mapped[str] = mapped_column(unique=True)
    specialty: Mapped[str]
    stacks: Mapped[list[str]] = mapped_column(ARRAY(Text))
    difficulty: Mapped[Difficulty] = mapped_column(
        Enum(Difficulty, name="difficulty", values_callable=enum_values)
    )
    budget_min_cents: Mapped[int]
    budget_max_cents: Mapped[int]
    deadline_days: Mapped[int]
    title_template: Mapped[str] = mapped_column(Text)
    brief_template: Mapped[str] = mapped_column(Text)
    placeholders: Mapped[dict[str, list[str]]] = mapped_column(JSONB)
    persona: Mapped[Persona] = mapped_column(
        Enum(Persona, name="persona", values_callable=enum_values)
    )
    gotchas: Mapped[list[str]] = mapped_column(JSONB)
    checklist: Mapped[list[dict[str, object]]] = mapped_column(JSONB)
    change_request: Mapped[str | None] = mapped_column(Text)
    active: Mapped[bool] = mapped_column(default=True, server_default="true")
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[UpdatedAt]
