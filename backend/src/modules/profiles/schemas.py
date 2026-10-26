from __future__ import annotations

import uuid

from src.core.schemas import BaseSchema
from src.modules.profiles.models import Grade, Specialty


class ProfileUpdate(BaseSchema):
    grade: Grade
    specialty: Specialty
    stacks: list[str]
    bio: str = ""
    email_notifications: bool = True


class ProfileResponse(BaseSchema):
    id: uuid.UUID
    user_id: uuid.UUID
    grade: Grade
    specialty: Specialty
    stacks: list[str]
    bio: str
    email_notifications: bool
