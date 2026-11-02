from __future__ import annotations

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import get_session
from src.modules.orders.dependencies import get_order_service
from src.modules.orders.service import OrderService
from src.modules.portfolio.repository import PortfolioRepository
from src.modules.portfolio.service import PortfolioService
from src.modules.review.dependencies import build_review_service, get_review_service
from src.modules.review.service import ReviewService
from src.modules.users.dependencies import build_user_service, get_user_service
from src.modules.users.service import UserService


async def build_portfolio_service(session: AsyncSession) -> PortfolioService:
    """Wire PortfolioService outside a request (job processors) through the same DI providers."""
    review_service = await build_review_service(session)
    return PortfolioService(
        session,
        PortfolioRepository(session),
        review_service.order_service,
        review_service,
        build_user_service(session),
    )


async def get_portfolio_service(
    session: AsyncSession = Depends(get_session),
    order_service: OrderService = Depends(get_order_service),
    review_service: ReviewService = Depends(get_review_service),
    user_service: UserService = Depends(get_user_service),
) -> PortfolioService:
    return PortfolioService(
        session, PortfolioRepository(session), order_service, review_service, user_service
    )
