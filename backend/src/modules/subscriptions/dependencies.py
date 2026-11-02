from __future__ import annotations

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import get_session
from src.modules.subscriptions.repository import SubscriptionRepository
from src.modules.subscriptions.service import QuotaService


async def get_quota_service(session: AsyncSession = Depends(get_session)) -> QuotaService:
    return QuotaService(session, SubscriptionRepository(session))
