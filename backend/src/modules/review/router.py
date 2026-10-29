from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends

from src.modules.review.dependencies import get_review_service
from src.modules.review.schemas import ReviewResponse
from src.modules.review.service import ReviewService
from src.modules.users.dependencies import require_user
from src.modules.users.models import User

router = APIRouter(prefix="/orders", tags=["reviews"])


@router.get("/{order_id}/review", response_model=ReviewResponse)
async def get_review(
    order_id: uuid.UUID,
    user: User = Depends(require_user),
    service: ReviewService = Depends(get_review_service),
) -> ReviewResponse:
    return ReviewResponse.model_validate(await service.get_for_user(order_id, user.id))
