from __future__ import annotations

import uuid
from typing import Annotated

from pydantic import Field

from src.core.schemas import BaseSchema, CleanStr
from src.modules.profiles.models import Grade, Specialty

MAX_STACKS = 20
MAX_STACK_CHARS = 50
MAX_BIO_CHARS = 2000


class ProfileUpdate(BaseSchema):
    grade: Grade
    specialty: Specialty
    stacks: list[Annotated[CleanStr, Field(max_length=MAX_STACK_CHARS)]] = Field(
        max_length=MAX_STACKS
    )
    bio: CleanStr = Field(default="", max_length=MAX_BIO_CHARS)
    email_notifications: bool = True


class ProfileResponse(BaseSchema):
    id: uuid.UUID
    user_id: uuid.UUID
    grade: Grade
    specialty: Specialty
    stacks: list[str]
    bio: str
    email_notifications: bool
