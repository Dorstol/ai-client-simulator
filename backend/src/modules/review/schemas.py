from __future__ import annotations

import uuid

from pydantic import Field

from src.core.schemas import BaseSchema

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
