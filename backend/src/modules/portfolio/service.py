from __future__ import annotations

import re
import secrets
import unicodedata
import uuid

from beartype import beartype
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.orders.models import OrderStatus
from src.modules.orders.service import OrderService
from src.modules.portfolio.exceptions import PortfolioCaseNotFound, PortfolioNotFound
from src.modules.portfolio.models import PortfolioCase, PortfolioProfile
from src.modules.portfolio.repository import PortfolioRepository
from src.modules.review.service import ReviewService
from src.modules.users.service import UserService

BRIEF_SUMMARY_CHARS = 300
SLUG_NAME_CHARS = 30
SLUG_ATTEMPTS = 5
FALLBACK_SLUG_NAME = "freelancer"


def build_slug(name: str) -> str:
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    base = re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")[:SLUG_NAME_CHARS].strip("-")
    # The random suffix keeps the URL unguessable from the name alone and unique across users.
    return f"{base or FALLBACK_SLUG_NAME}-{secrets.token_hex(5)}"


@beartype
class PortfolioService:
    def __init__(
        self,
        session: AsyncSession,
        repository: PortfolioRepository,
        order_service: OrderService,
        review_service: ReviewService,
        user_service: UserService,
    ) -> None:
        self.session = session
        self.repository = repository
        self.order_service = order_service
        self.review_service = review_service
        self.user_service = user_service

    async def create_from_review(self, order_id: uuid.UUID) -> PortfolioCase | None:
        """Idempotent: a re-run returns the stored case. None for orders that did not pass."""
        existing = await self.repository.get_case_by_order(order_id)
        if existing is not None:
            return existing
        order = await self.order_service.get_by_id(order_id)
        review = await self.review_service.get_by_order(order_id)
        if order.status != OrderStatus.REVIEWED or review is None or order.delivered_url is None:
            return None
        await self._ensure_profile(order.user_id)
        created = await self.repository.insert_case_if_absent(
            order_id=order.id,
            user_id=order.user_id,
            title=order.title,
            brief_summary=order.brief[:BRIEF_SUMMARY_CHARS],
            agreed_price_cents=order.agreed_price_cents,
            url=order.delivered_url,
            total=review.total,
            checklist=review.checklist,
            communication=review.communication,
            deadline=review.deadline,
            review_text=review.review_text,
        )
        await self.session.commit()
        if created is not None:
            return created
        return await self.repository.get_case_by_order(order_id)

    async def list_for_user(
        self, user_id: uuid.UUID
    ) -> tuple[PortfolioProfile | None, list[PortfolioCase]]:
        profile = await self.repository.get_profile_by_user(user_id)
        return profile, await self.repository.list_cases(user_id, only_public=False)

    async def set_visibility(
        self, user_id: uuid.UUID, case_id: uuid.UUID, is_public: bool
    ) -> PortfolioCase:
        case = await self.repository.get_case_for_user(case_id, user_id)
        if case is None:
            raise PortfolioCaseNotFound()
        case.is_public = is_public
        if is_public:
            # Publishing a case is the owner's consent to the page itself.
            profile = await self._ensure_profile(user_id)
            profile.is_public = True
        await self.session.commit()
        return case

    async def get_public(self, slug: str) -> tuple[PortfolioProfile, list[PortfolioCase]]:
        profile = await self.repository.get_profile_by_slug(slug)
        if profile is None or not profile.is_public:
            raise PortfolioNotFound()
        cases = await self.repository.list_cases(profile.user_id, only_public=True)
        return profile, cases

    async def _ensure_profile(self, user_id: uuid.UUID) -> PortfolioProfile:
        profile = await self.repository.get_profile_by_user(user_id)
        if profile is not None:
            return profile
        user = await self.user_service.get(user_id)
        name = user.name if user is not None else ""
        for _ in range(SLUG_ATTEMPTS):
            created = await self.repository.insert_profile_if_absent(user_id, build_slug(name))
            if created is not None:
                return created
            # Either a concurrent run created the profile, or the slug collided: retry.
            profile = await self.repository.get_profile_by_user(user_id)
            if profile is not None:
                return profile
        raise RuntimeError("could not allocate a unique portfolio slug")
