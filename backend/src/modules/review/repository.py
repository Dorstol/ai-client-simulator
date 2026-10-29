from __future__ import annotations

import uuid
from datetime import datetime

from beartype import beartype
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.orders.models import FailReason
from src.modules.review.models import Review


@beartype
class ReviewRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_order(self, order_id: uuid.UUID) -> Review | None:
        statement = (
            select(Review)
            .where(Review.order_id == order_id)
            .execution_options(populate_existing=True)
        )
        return await self.session.scalar(statement)

    async def insert_if_absent(
        self,
        *,
        order_id: uuid.UUID,
        total: int,
        checklist: int,
        communication: int,
        deadline: int,
        fail_reason: FailReason | None,
        strengths: list[str],
        gaps: list[str],
        review_text: str,
        report: dict[str, object],
        reviewed_at: datetime,
    ) -> Review | None:
        """None when a review for the order already exists (a concurrent run stored it first)."""
        statement = (
            insert(Review)
            .values(
                id=uuid.uuid4(),
                order_id=order_id,
                total=total,
                checklist=checklist,
                communication=communication,
                deadline=deadline,
                fail_reason=fail_reason,
                strengths=strengths,
                gaps=gaps,
                review_text=review_text,
                report=report,
                reviewed_at=reviewed_at,
            )
            .on_conflict_do_nothing(index_elements=[Review.order_id])
            .returning(Review)
        )
        return await self.session.scalar(statement)
