from __future__ import annotations

from datetime import datetime

from src.core.schemas import BaseSchema
from src.modules.subscriptions.models import Plan


class SubscriptionResponse(BaseSchema):
    plan: Plan
    effective_plan: Plan
    limit: int
    used: int
    current_period_end: datetime | None
