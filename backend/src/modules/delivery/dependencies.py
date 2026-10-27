from __future__ import annotations

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import get_session
from src.core.jobs.dependencies import get_job_service
from src.core.jobs.service import JobService
from src.modules.delivery.service import DeliveryService
from src.modules.delivery.url_guard import UrlGuard
from src.modules.orders.dependencies import get_order_service
from src.modules.orders.service import OrderService


def get_url_guard() -> UrlGuard:
    return UrlGuard()


async def get_delivery_service(
    session: AsyncSession = Depends(get_session),
    order_service: OrderService = Depends(get_order_service),
    job_service: JobService = Depends(get_job_service),
    url_guard: UrlGuard = Depends(get_url_guard),
) -> DeliveryService:
    return DeliveryService(session, order_service, job_service, url_guard)
