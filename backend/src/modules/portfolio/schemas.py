from __future__ import annotations

import uuid
from datetime import datetime

from src.core.schemas import BaseSchema


class PortfolioCaseJobInput(BaseSchema):
    order_id: uuid.UUID


class PortfolioCaseVisibilityUpdate(BaseSchema):
    is_public: bool


class PortfolioCaseResponse(BaseSchema):
    id: uuid.UUID
    order_id: uuid.UUID
    title: str
    brief_summary: str
    agreed_price_cents: int | None
    url: str
    total: int
    checklist: int
    communication: int
    deadline: int
    review_text: str
    is_public: bool
    created_at: datetime


class PortfolioResponse(BaseSchema):
    slug: str | None
    is_public: bool
    cases: list[PortfolioCaseResponse]


class PublicPortfolioCase(BaseSchema):
    # No ids, email or user reference: public pages must not identify the account.
    title: str
    brief_summary: str
    agreed_price_cents: int | None
    url: str
    total: int
    checklist: int
    communication: int
    deadline: int
    review_text: str
    created_at: datetime


class PublicPortfolioResponse(BaseSchema):
    slug: str
    simulated: bool = True
    cases: list[PublicPortfolioCase]
