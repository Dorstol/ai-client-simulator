from __future__ import annotations

from fastapi import Depends, Query
from fastapi.exceptions import RequestValidationError

from src.modules.feed.schemas import FeedDifficulty, FeedFilters
from src.modules.feed.service import FeedService
from src.modules.library.dependencies import get_library_service
from src.modules.library.service import LibraryService
from src.modules.orders.dependencies import get_order_service
from src.modules.orders.service import OrderService
from src.modules.profiles.dependencies import get_profile_service
from src.modules.profiles.service import ProfileService


def _invalid(field: str, message: str, value: object) -> RequestValidationError:
    return RequestValidationError(
        [{"type": "value_error", "loc": ("query", field), "msg": message, "input": value}]
    )


async def get_feed_filters(
    stacks: str | None = Query(None, description="Comma-separated stacks"),
    budget_min: int | None = Query(None, ge=0),
    budget_max: int | None = Query(None, ge=0),
    max_deadline_days: int | None = Query(None, ge=1),
    difficulty: FeedDifficulty | None = None,
) -> FeedFilters:
    stack_list: list[str] | None = None
    if stacks is not None:
        stack_list = [s.strip().lower() for s in stacks.split(",") if s.strip()]
        if not stack_list:
            raise _invalid("stacks", "stacks must contain at least one value", stacks)
    if budget_min is not None and budget_max is not None and budget_min > budget_max:
        raise _invalid("budget_min", "budget_min must not exceed budget_max", budget_min)
    return FeedFilters(
        stacks=stack_list,
        budget_min_cents=budget_min,
        budget_max_cents=budget_max,
        max_deadline_days=max_deadline_days,
        difficulty=difficulty,
    )


async def get_feed_service(
    library_service: LibraryService = Depends(get_library_service),
    order_service: OrderService = Depends(get_order_service),
    profile_service: ProfileService = Depends(get_profile_service),
) -> FeedService:
    return FeedService(library_service, order_service, profile_service)
