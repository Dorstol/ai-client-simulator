from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import Field

from src.core.schemas import BaseSchema
from src.modules.orders.models import FailReason

MAX_LIST_ITEMS = 8
MAX_ITEM_CHARS = 400
MAX_REVIEW_CHARS = 4000


class ReviewOutput(BaseSchema):
    communication_score: int = Field(ge=0, le=100)
    strengths: list[str] = Field(max_length=MAX_LIST_ITEMS)
    gaps: list[str] = Field(max_length=MAX_LIST_ITEMS)
    review_text: str = Field(min_length=1, max_length=MAX_REVIEW_CHARS)


class ReviewJobInput(BaseSchema):
    order_id: uuid.UUID


class ReviewResponse(BaseSchema):
    # No `report`: it carries check ids and page evidence that must stay internal.
    id: uuid.UUID
    order_id: uuid.UUID
    total: int
    checklist: int
    communication: int
    deadline: int
    fail_reason: FailReason | None
    strengths: list[str]
    gaps: list[str]
    review_text: str
    reviewed_at: datetime
