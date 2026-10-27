from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends

from src.modules.delivery.dependencies import get_delivery_service
from src.modules.delivery.schemas import DeliveryCreate
from src.modules.delivery.service import DeliveryService
from src.modules.orders.schemas import OrderResponse
from src.modules.users.dependencies import require_user
from src.modules.users.models import User

router = APIRouter(prefix="/orders", tags=["delivery"])


@router.post("/{order_id}/deliver", response_model=OrderResponse)
async def deliver_order(
    order_id: uuid.UUID,
    body: DeliveryCreate,
    user: User = Depends(require_user),
    service: DeliveryService = Depends(get_delivery_service),
) -> OrderResponse:
    """Submit the public URL of the finished work; an automated review is queued."""
    order = await service.submit(
        order_id, user.id, body.url, body.declared_stack, body.repo_url, now=datetime.now(UTC)
    )
    return OrderResponse.model_validate(order)
