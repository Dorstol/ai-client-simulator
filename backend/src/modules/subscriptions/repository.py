from __future__ import annotations

import uuid
from datetime import datetime

from beartype import beartype
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.subscriptions.models import Plan, Subscription


@beartype
class SubscriptionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_user(self, user_id: uuid.UUID) -> Subscription | None:
        return await self.session.scalar(
            select(Subscription).where(Subscription.user_id == user_id)
        )

    async def upsert(
        self, user_id: uuid.UUID, plan: Plan, current_period_end: datetime | None
    ) -> Subscription:
        values = {"plan": plan, "current_period_end": current_period_end}
        statement = (
            insert(Subscription)
            .values(user_id=user_id, **values)
            .on_conflict_do_update(
                index_elements=[Subscription.user_id], set_=values | {"updated_at": func.now()}
            )
            .returning(Subscription)
            .execution_options(populate_existing=True)
        )
        subscription = (await self.session.scalars(statement)).one()
        await self.session.flush()
        return subscription
