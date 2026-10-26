from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query

from src.modules.feed.dependencies import get_feed_filters, get_feed_service
from src.modules.feed.schemas import FeedFilters, FeedItem
from src.modules.feed.service import FeedService
from src.modules.users.dependencies import require_user
from src.modules.users.models import User

router = APIRouter(prefix="/feed", tags=["feed"])


@router.get("", response_model=list[FeedItem])
async def get_feed(
    filters: FeedFilters = Depends(get_feed_filters),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user: User = Depends(require_user),
    service: FeedService = Depends(get_feed_service),
) -> list[FeedItem]:
    return await service.list_for_user(
        user.id, filters, now=datetime.now(UTC), limit=limit, offset=offset
    )
