from __future__ import annotations

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import get_session
from src.core.jobs.dependencies import get_job_service
from src.core.jobs.repository import JobRepository
from src.core.jobs.service import JobService
from src.modules.chat.client_agent import ClientAgent
from src.modules.chat.repository import ChatRepository
from src.modules.chat.service import ChatService
from src.modules.library.dependencies import get_library_service
from src.modules.library.service import LibraryService
from src.modules.orders.dependencies import get_order_service
from src.modules.orders.service import OrderService
from src.modules.profiles.dependencies import get_profile_service
from src.modules.subscriptions.dependencies import get_quota_service


async def get_chat_service(
    session: AsyncSession = Depends(get_session),
    order_service: OrderService = Depends(get_order_service),
    library_service: LibraryService = Depends(get_library_service),
) -> ChatService:
    return ChatService(
        session,
        ChatRepository(session),
        order_service,
        library_service,
        JobService(session, JobRepository(session)),
    )


async def build_chat_service(
    session: AsyncSession, *, agent: ClientAgent | None = None
) -> ChatService:
    """Wire ChatService outside a request (job processors) through the same DI providers."""
    library_service = await get_library_service(session)
    job_service = await get_job_service(session)
    order_service = await get_order_service(
        session=session,
        library_service=library_service,
        profile_service=await get_profile_service(session),
        job_service=job_service,
        quota_service=await get_quota_service(session),
    )
    return ChatService(
        session,
        ChatRepository(session),
        order_service,
        library_service,
        job_service,
        agent=agent,
    )
