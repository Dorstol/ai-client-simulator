from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends

from src.modules.orders.dependencies import get_order_service
from src.modules.orders.schemas import OrderCreate, OrderResponse
from src.modules.orders.service import OrderService
from src.modules.users.dependencies import require_user
from src.modules.users.models import User

router = APIRouter(prefix="/orders", tags=["orders"])


@router.post("", response_model=OrderResponse, status_code=201)
async def apply_to_order(
    body: OrderCreate,
    user: User = Depends(require_user),
    service: OrderService = Depends(get_order_service),
) -> OrderResponse:
    order = await service.apply(user.id, body.library_order_id, now=datetime.now(UTC))
    return OrderResponse.model_validate(order)


@router.get("", response_model=list[OrderResponse])
async def list_orders(
    user: User = Depends(require_user),
    service: OrderService = Depends(get_order_service),
) -> list[OrderResponse]:
    return [OrderResponse.model_validate(o) for o in await service.list_for_user(user.id)]


@router.get("/{order_id}", response_model=OrderResponse)
async def get_order(
    order_id: uuid.UUID,
    user: User = Depends(require_user),
    service: OrderService = Depends(get_order_service),
) -> OrderResponse:
    return OrderResponse.model_validate(await service.get(order_id, user.id))


@router.post("/{order_id}/confirm", response_model=OrderResponse)
async def confirm_order(
    order_id: uuid.UUID,
    user: User = Depends(require_user),
    service: OrderService = Depends(get_order_service),
) -> OrderResponse:
    order = await service.confirm_agreement(order_id, user.id, now=datetime.now(UTC))
    return OrderResponse.model_validate(order)
