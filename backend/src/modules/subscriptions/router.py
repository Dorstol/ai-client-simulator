from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends

from src.modules.orders.dependencies import get_order_service
from src.modules.orders.service import OrderService
from src.modules.subscriptions.dependencies import get_quota_service
from src.modules.subscriptions.models import Plan
from src.modules.subscriptions.schemas import SubscriptionResponse
from src.modules.subscriptions.service import QuotaService
from src.modules.users.dependencies import require_user
from src.modules.users.models import User

router = APIRouter(tags=["subscriptions"])
dev_billing_router = APIRouter(prefix="/billing", tags=["billing"])


async def _current(
    user: User, quota: QuotaService, orders: OrderService, now: datetime
) -> SubscriptionResponse:
    status = await quota.status(user.id, now=now, count_applications=orders.count_applications)
    return SubscriptionResponse(
        plan=status.plan,
        effective_plan=status.effective_plan,
        limit=status.limit,
        used=status.used,
        current_period_end=status.current_period_end,
    )


@router.get("/subscription", response_model=SubscriptionResponse)
async def get_subscription(
    user: User = Depends(require_user),
    quota: QuotaService = Depends(get_quota_service),
    orders: OrderService = Depends(get_order_service),
) -> SubscriptionResponse:
    return await _current(user, quota, orders, datetime.now(UTC))


@dev_billing_router.post("/dev-upgrade", response_model=SubscriptionResponse)
async def dev_upgrade(
    user: User = Depends(require_user),
    quota: QuotaService = Depends(get_quota_service),
    orders: OrderService = Depends(get_order_service),
) -> SubscriptionResponse:
    now = datetime.now(UTC)
    await quota.upgrade(user.id, Plan.PRO, now=now)
    return await _current(user, quota, orders, now)
