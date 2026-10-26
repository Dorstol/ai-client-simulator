from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.chat.dependencies import build_chat_service
from src.modules.library.dependencies import get_library_service
from src.modules.lifecycle.service import LifecycleService
from src.modules.users.dependencies import get_user_service


async def build_lifecycle_service(session: AsyncSession) -> LifecycleService:
    """Wire LifecycleService outside a request (job processors) through the same DI providers."""
    chat_service = await build_chat_service(session)
    return LifecycleService(
        chat_service.order_service,
        chat_service,
        await get_library_service(session),
        await get_user_service(session),
    )
