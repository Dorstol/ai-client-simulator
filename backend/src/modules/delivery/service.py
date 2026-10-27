from __future__ import annotations

import re
import uuid
from datetime import datetime, timedelta

from beartype import beartype
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import settings
from src.core.jobs.service import JobService
from src.modules.delivery.exceptions import (
    DeclaredStackInvalid,
    DeliveryNotAllowed,
    DeliveryWindowClosed,
    InvalidRepoUrl,
)
from src.modules.delivery.url_guard import UrlGuard
from src.modules.orders.exceptions import InvalidOrderTransition
from src.modules.orders.models import Order, OrderStatus
from src.modules.orders.service import OrderService

REVIEW_DELIVERY_JOB = "review_delivery"
MAX_STACK_ITEMS = 10
MAX_STACK_ITEM_LENGTH = 50
GITHUB_REPO = re.compile(
    r"https://github\.com/(?P<owner>[A-Za-z0-9][A-Za-z0-9-]{0,38})/(?P<repo>[A-Za-z0-9._-]{1,100})/?"
)


@beartype
def normalize_repo_url(repo_url: str | None) -> str | None:
    """Accept only https://github.com/<owner>/<repo>; nothing is fetched here."""
    if repo_url is None or not repo_url.strip():
        return None
    match = GITHUB_REPO.fullmatch(repo_url.strip())
    if match is None:
        raise InvalidRepoUrl()
    repo = match["repo"].removesuffix(".git")
    if repo in {"", ".", ".."}:
        raise InvalidRepoUrl()
    return f"https://github.com/{match['owner']}/{repo}"


@beartype
def normalize_declared_stack(declared_stack: str) -> list[str]:
    """Split on commas, lowercase and dedupe: 'Vue, NUXT ,vue' -> ['vue', 'nuxt']."""
    stacks = list(
        dict.fromkeys(part.strip().lower() for part in declared_stack.split(",") if part.strip())
    )
    if (
        not stacks
        or len(stacks) > MAX_STACK_ITEMS
        or any(len(stack) > MAX_STACK_ITEM_LENGTH for stack in stacks)
    ):
        raise DeclaredStackInvalid()
    return stacks


@beartype
class DeliveryService:
    def __init__(
        self,
        session: AsyncSession,
        order_service: OrderService,
        job_service: JobService,
        url_guard: UrlGuard,
    ) -> None:
        self.session = session
        self.order_service = order_service
        self.job_service = job_service
        self.url_guard = url_guard

    async def submit(
        self,
        order_id: uuid.UUID,
        user_id: uuid.UUID,
        url: str,
        declared_stack: str,
        repo_url: str | None,
        *,
        now: datetime,
    ) -> Order:
        """Deliver an in-progress order; late work is accepted until deadline + grace inclusive.

        order_expire runs at exactly deadline + grace, so both may race at that instant; the
        compare-and-swap in mark_delivered lets exactly one of them win.
        """
        order = await self.order_service.get(order_id, user_id)
        if order.status != OrderStatus.IN_PROGRESS or order.deadline_at is None:
            raise DeliveryNotAllowed()
        if now > order.deadline_at + timedelta(hours=settings.late_grace_hours):
            raise DeliveryWindowClosed()
        safe_url = await self.url_guard.validate(url.strip())
        canonical_repo_url = normalize_repo_url(repo_url)
        stacks = normalize_declared_stack(declared_stack)
        try:
            delivered = await self.order_service.mark_delivered(
                order_id,
                user_id,
                url=safe_url.url,
                repo_url=canonical_repo_url,
                declared_stack=stacks,
                now=now,
                commit=False,
            )
        except InvalidOrderTransition:
            raise DeliveryNotAllowed() from None
        await self.job_service.enqueue(
            REVIEW_DELIVERY_JOB,
            {"order_id": str(order_id)},
            run_at=now,
            dedupe_key=f"review:{order_id}",
            commit=False,
        )
        await self.session.commit()
        return delivered
