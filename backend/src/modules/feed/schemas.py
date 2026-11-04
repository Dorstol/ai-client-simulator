from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from src.core.schemas import BaseSchema
from src.modules.feed.competition import Competition

type FeedDifficulty = Literal["easy", "medium"]


class FeedFilters(BaseSchema):
    stacks: list[str] | None = None
    budget_min_cents: int | None = None
    budget_max_cents: int | None = None
    max_deadline_days: int | None = None
    difficulty: FeedDifficulty | None = None


class FeedItem(BaseSchema):
    library_order_id: uuid.UUID
    title: str
    description: str
    # The same rendering (same per-user seed) as the order's brief after applying.
    brief: str
    stacks: list[str]
    difficulty: str
    budget_min_cents: int
    budget_max_cents: int
    deadline_days: int
    competition: Competition
    posted_at: datetime
    simulated: Literal[True] = True
