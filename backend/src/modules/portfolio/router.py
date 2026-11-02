from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends

from src.modules.portfolio.dependencies import get_portfolio_service
from src.modules.portfolio.schemas import (
    PortfolioCaseResponse,
    PortfolioCaseVisibilityUpdate,
    PortfolioResponse,
    PublicPortfolioCase,
    PublicPortfolioResponse,
)
from src.modules.portfolio.service import PortfolioService
from src.modules.users.dependencies import require_user
from src.modules.users.models import User

router = APIRouter(tags=["portfolio"])


@router.get("/portfolio", response_model=PortfolioResponse)
async def get_portfolio(
    user: User = Depends(require_user),
    service: PortfolioService = Depends(get_portfolio_service),
) -> PortfolioResponse:
    profile, cases = await service.list_for_user(user.id)
    return PortfolioResponse(
        slug=profile.slug if profile else None,
        is_public=profile.is_public if profile else False,
        cases=[PortfolioCaseResponse.model_validate(case) for case in cases],
    )


@router.patch("/portfolio/cases/{case_id}", response_model=PortfolioCaseResponse)
async def set_case_visibility(
    case_id: uuid.UUID,
    body: PortfolioCaseVisibilityUpdate,
    user: User = Depends(require_user),
    service: PortfolioService = Depends(get_portfolio_service),
) -> PortfolioCaseResponse:
    case = await service.set_visibility(user.id, case_id, body.is_public)
    return PortfolioCaseResponse.model_validate(case)


@router.get("/public/portfolios/{slug}", response_model=PublicPortfolioResponse)
async def get_public_portfolio(
    slug: str,
    service: PortfolioService = Depends(get_portfolio_service),
) -> PublicPortfolioResponse:
    profile, cases = await service.get_public(slug)
    return PublicPortfolioResponse(
        slug=profile.slug,
        cases=[PublicPortfolioCase.model_validate(case) for case in cases],
    )
