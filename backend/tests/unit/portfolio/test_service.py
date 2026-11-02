from __future__ import annotations

import uuid

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from src.modules.orders.models import FailReason, OrderStatus
from src.modules.orders.service import OrderService
from src.modules.portfolio.exceptions import PortfolioCaseNotFound, PortfolioNotFound
from src.modules.portfolio.models import PortfolioCase
from src.modules.portfolio.service import PortfolioService
from src.modules.review.service import ReviewService

from tests.unit.chat.conftest import MakeOrder, MakeUser
from tests.unit.portfolio.conftest import reviewed_order


async def test_failed_order_creates_no_case(
    portfolio_service: PortfolioService, make_order: MakeOrder, order_service: OrderService
) -> None:
    order = await make_order(OrderStatus.APPLIED)
    await order_service.transition(
        order.id, OrderStatus.FAILED, fail_reason=FailReason.LOST_TO_COMPETITOR
    )

    assert await portfolio_service.create_from_review(order.id) is None


async def test_cases_are_private_by_default(
    portfolio_service: PortfolioService,
    review_service: ReviewService,
    db_session: AsyncSession,
    make_order: MakeOrder,
) -> None:
    order = await reviewed_order(db_session, make_order, review_service)

    case = await portfolio_service.create_from_review(order.id)

    assert case is not None
    assert case.is_public is False
    assert case.review_text


async def test_creating_case_twice_is_idempotent(
    portfolio_service: PortfolioService,
    review_service: ReviewService,
    db_session: AsyncSession,
    make_order: MakeOrder,
) -> None:
    order = await reviewed_order(db_session, make_order, review_service)

    first = await portfolio_service.create_from_review(order.id)
    second = await portfolio_service.create_from_review(order.id)

    assert first is not None and second is not None
    assert first.id == second.id
    count = await db_session.scalar(select(func.count()).select_from(PortfolioCase))
    assert count == 1


async def test_set_visibility_rejects_foreign_case(
    portfolio_service: PortfolioService,
    review_service: ReviewService,
    db_session: AsyncSession,
    make_order: MakeOrder,
) -> None:
    order = await reviewed_order(db_session, make_order, review_service)
    case = await portfolio_service.create_from_review(order.id)
    assert case is not None

    with pytest.raises(PortfolioCaseNotFound):
        await portfolio_service.set_visibility(uuid.uuid4(), case.id, True)

    assert case.is_public is False


async def test_set_visibility_publishes_profile(
    portfolio_service: PortfolioService,
    review_service: ReviewService,
    db_session: AsyncSession,
    make_order: MakeOrder,
    user_id: uuid.UUID,
) -> None:
    order = await reviewed_order(db_session, make_order, review_service)
    case = await portfolio_service.create_from_review(order.id)
    assert case is not None
    profile, _ = await portfolio_service.list_for_user(user_id)
    assert profile is not None and profile.is_public is False

    await portfolio_service.set_visibility(user_id, case.id, True)

    public_profile, cases = await portfolio_service.get_public(profile.slug)
    assert public_profile.id == profile.id
    assert [c.id for c in cases] == [case.id]


async def test_unpublished_profile_is_not_found(
    portfolio_service: PortfolioService,
    review_service: ReviewService,
    db_session: AsyncSession,
    make_order: MakeOrder,
    user_id: uuid.UUID,
) -> None:
    order = await reviewed_order(db_session, make_order, review_service)
    await portfolio_service.create_from_review(order.id)
    profile, _ = await portfolio_service.list_for_user(user_id)
    assert profile is not None

    with pytest.raises(PortfolioNotFound):
        await portfolio_service.get_public(profile.slug)
    with pytest.raises(PortfolioNotFound):
        await portfolio_service.get_public("nobody-0000")


async def test_profile_is_created_once_with_unique_slugs(
    portfolio_service: PortfolioService,
    review_service: ReviewService,
    db_session: AsyncSession,
    make_order: MakeOrder,
    make_user: MakeUser,
    user_id: uuid.UUID,
) -> None:
    other_id = await make_user("grace@example.com")
    first = await reviewed_order(db_session, make_order, review_service)
    other = await reviewed_order(
        db_session, make_order, review_service, owner_id=other_id, slug="other-site"
    )
    await portfolio_service.create_from_review(first.id)
    await portfolio_service.create_from_review(other.id)

    mine, _ = await portfolio_service.list_for_user(user_id)
    theirs, _ = await portfolio_service.list_for_user(other_id)

    assert mine is not None and theirs is not None
    assert mine.slug != theirs.slug
