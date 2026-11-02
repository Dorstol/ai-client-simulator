from __future__ import annotations

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import get_session
from src.core.jobs.dependencies import get_job_service
from src.core.jobs.service import JobService
from src.modules.library.dependencies import get_library_service
from src.modules.library.service import LibraryService
from src.modules.orders.repository import OrderRepository
from src.modules.orders.service import OrderService
from src.modules.profiles.dependencies import get_profile_service
from src.modules.profiles.service import ProfileService
from src.modules.subscriptions.dependencies import get_quota_service
from src.modules.subscriptions.service import QuotaService


async def get_order_service(
    session: AsyncSession = Depends(get_session),
    library_service: LibraryService = Depends(get_library_service),
    profile_service: ProfileService = Depends(get_profile_service),
    job_service: JobService = Depends(get_job_service),
    quota_service: QuotaService = Depends(get_quota_service),
) -> OrderService:
    return OrderService(
        session,
        OrderRepository(session),
        library_service,
        profile_service,
        job_service,
        quota_service,
    )
