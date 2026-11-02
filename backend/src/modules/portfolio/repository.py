from __future__ import annotations

import uuid

from beartype import beartype
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.portfolio.models import PortfolioCase, PortfolioProfile


@beartype
class PortfolioRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_case_by_order(self, order_id: uuid.UUID) -> PortfolioCase | None:
        statement = (
            select(PortfolioCase)
            .where(PortfolioCase.order_id == order_id)
            .execution_options(populate_existing=True)
        )
        return await self.session.scalar(statement)

    async def get_case_for_user(
        self, case_id: uuid.UUID, user_id: uuid.UUID
    ) -> PortfolioCase | None:
        statement = (
            select(PortfolioCase)
            .where(PortfolioCase.id == case_id, PortfolioCase.user_id == user_id)
            .execution_options(populate_existing=True)
        )
        return await self.session.scalar(statement)

    async def list_cases(self, user_id: uuid.UUID, *, only_public: bool) -> list[PortfolioCase]:
        statement = (
            select(PortfolioCase)
            .where(PortfolioCase.user_id == user_id)
            .order_by(PortfolioCase.created_at.desc(), PortfolioCase.id)
            .execution_options(populate_existing=True)
        )
        if only_public:
            statement = statement.where(PortfolioCase.is_public.is_(True))
        return list((await self.session.scalars(statement)).all())

    async def insert_case_if_absent(
        self,
        *,
        order_id: uuid.UUID,
        user_id: uuid.UUID,
        title: str,
        brief_summary: str,
        agreed_price_cents: int | None,
        url: str,
        total: int,
        checklist: int,
        communication: int,
        deadline: int,
        review_text: str,
    ) -> PortfolioCase | None:
        """None when a case for the order already exists."""
        statement = (
            insert(PortfolioCase)
            .values(
                id=uuid.uuid4(),
                order_id=order_id,
                user_id=user_id,
                title=title,
                brief_summary=brief_summary,
                agreed_price_cents=agreed_price_cents,
                url=url,
                total=total,
                checklist=checklist,
                communication=communication,
                deadline=deadline,
                review_text=review_text,
                is_public=False,
            )
            .on_conflict_do_nothing(index_elements=[PortfolioCase.order_id])
            .returning(PortfolioCase)
        )
        return await self.session.scalar(statement)

    async def get_profile_by_user(self, user_id: uuid.UUID) -> PortfolioProfile | None:
        statement = (
            select(PortfolioProfile)
            .where(PortfolioProfile.user_id == user_id)
            .execution_options(populate_existing=True)
        )
        return await self.session.scalar(statement)

    async def get_profile_by_slug(self, slug: str) -> PortfolioProfile | None:
        statement = (
            select(PortfolioProfile)
            .where(PortfolioProfile.slug == slug)
            .execution_options(populate_existing=True)
        )
        return await self.session.scalar(statement)

    async def insert_profile_if_absent(
        self, user_id: uuid.UUID, slug: str
    ) -> PortfolioProfile | None:
        """None when the user already has a profile or the slug is taken."""
        statement = (
            insert(PortfolioProfile)
            .values(id=uuid.uuid4(), user_id=user_id, slug=slug, is_public=False)
            .on_conflict_do_nothing()
            .returning(PortfolioProfile)
        )
        return await self.session.scalar(statement)
