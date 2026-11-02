from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from beartype import beartype
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import settings
from src.modules.subscriptions.exceptions import QuotaExceeded
from src.modules.subscriptions.models import Plan, Subscription
from src.modules.subscriptions.repository import SubscriptionRepository

PRO_PERIOD = timedelta(days=30)

# Counts the user's applications created in [start, end); supplied by the orders service so this
# module never touches orders' repository or models.
type ApplicationCounter = Callable[[uuid.UUID, datetime, datetime], Awaitable[int]]


@dataclass(frozen=True)
class QuotaStatus:
    plan: Plan
    effective_plan: Plan
    limit: int
    used: int
    current_period_end: datetime | None


def month_window(now: datetime) -> tuple[datetime, datetime]:
    moment = now.astimezone(UTC)
    start = datetime(moment.year, moment.month, 1, tzinfo=UTC)
    end = (
        datetime(moment.year + 1, 1, 1, tzinfo=UTC)
        if moment.month == 12
        else datetime(moment.year, moment.month + 1, 1, tzinfo=UTC)
    )
    return start, end


def effective_plan(subscription: Subscription | None, now: datetime) -> Plan:
    if subscription is None or subscription.plan == Plan.FREE:
        return Plan.FREE
    period_end = subscription.current_period_end
    if period_end is None or period_end <= now:
        return Plan.FREE
    return Plan.PRO


@beartype
class QuotaService:
    def __init__(self, session: AsyncSession, repository: SubscriptionRepository) -> None:
        self.session = session
        self.repository = repository

    async def status(
        self, user_id: uuid.UUID, *, now: datetime, count_applications: ApplicationCounter
    ) -> QuotaStatus:
        subscription = await self.repository.get_by_user(user_id)
        effective = effective_plan(subscription, now)
        start, end = month_window(now)
        return QuotaStatus(
            plan=subscription.plan if subscription else Plan.FREE,
            effective_plan=effective,
            limit=settings.plan_limits[effective.value],
            used=await count_applications(user_id, start, end),
            current_period_end=subscription.current_period_end if subscription else None,
        )

    async def check_can_apply(
        self, user_id: uuid.UUID, *, now: datetime, count_applications: ApplicationCounter
    ) -> None:
        """Callers must hold the per-user lock so the count cannot go stale before the insert."""
        status = await self.status(user_id, now=now, count_applications=count_applications)
        if status.used >= status.limit:
            raise QuotaExceeded(status.limit, status.used)

    async def upgrade(self, user_id: uuid.UUID, plan: Plan, *, now: datetime) -> Subscription:
        period_end = now + PRO_PERIOD if plan == Plan.PRO else None
        subscription = await self.repository.upsert(user_id, plan, period_end)
        await self.session.commit()
        return subscription
