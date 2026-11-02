from __future__ import annotations

import uuid

import src.worker  # noqa: F401  # pyright: ignore[reportUnusedImport]
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from src.core.jobs.models import Job
from src.core.jobs.processors import PROCESSOR_MAP
from src.modules.portfolio.models import PortfolioCase
from src.modules.portfolio.processors import CreatePortfolioCaseProcessor
from src.modules.portfolio.service import PortfolioService
from src.modules.review.service import CREATE_PORTFOLIO_CASE_JOB, ReviewService

from tests.unit.chat.conftest import MakeOrder, MakeUser
from tests.unit.portfolio.conftest import reviewed_order

PUBLIC_KEYS = {"slug", "simulated", "cases"}


async def make_case(
    db_session: AsyncSession,
    make_order: MakeOrder,
    review_service: ReviewService,
    portfolio_service: PortfolioService,
    slug: str = "bakery-landing",
) -> PortfolioCase:
    order = await reviewed_order(db_session, make_order, review_service, slug=slug)
    case = await portfolio_service.create_from_review(order.id)
    assert case is not None
    return case


async def test_public_endpoint_hides_private_cases(
    client: AsyncClient,
    db_session: AsyncSession,
    make_order: MakeOrder,
    review_service: ReviewService,
    portfolio_service: PortfolioService,
) -> None:
    public_case = await make_case(db_session, make_order, review_service, portfolio_service)
    owner = (await client.get("/api/v1/portfolio")).json()
    patched = await client.patch(
        f"/api/v1/portfolio/cases/{public_case.id}", json={"is_public": True}
    )
    assert patched.status_code == 200
    private_case = await make_case(
        db_session, make_order, review_service, portfolio_service, slug="other-site"
    )

    response = await client.get(f"/api/v1/public/portfolios/{owner['slug']}")

    assert response.status_code == 200
    titles = [c["title"] for c in response.json()["cases"]]
    assert titles == [public_case.title]
    owner_view = (await client.get("/api/v1/portfolio")).json()["cases"]
    assert {c["id"]: c["is_public"] for c in owner_view} == {
        str(public_case.id): True,
        str(private_case.id): False,
    }
    assert private_case.is_public is False


async def test_public_response_has_no_email_or_user_id(
    client: AsyncClient,
    db_session: AsyncSession,
    make_order: MakeOrder,
    review_service: ReviewService,
    portfolio_service: PortfolioService,
    user_id: uuid.UUID,
) -> None:
    case = await make_case(db_session, make_order, review_service, portfolio_service)
    await client.patch(f"/api/v1/portfolio/cases/{case.id}", json={"is_public": True})
    slug = (await client.get("/api/v1/portfolio")).json()["slug"]

    response = await client.get(f"/api/v1/public/portfolios/{slug}")

    body = response.json()
    assert body["simulated"] is True
    assert set(body) == PUBLIC_KEYS
    assert "review_text" in body["cases"][0]
    assert "ada@example.com" not in response.text
    assert str(user_id) not in response.text
    assert "report" not in response.text and "gaps" not in response.text


async def test_public_endpoint_requires_no_auth_and_404s_unknown_slug(
    client: AsyncClient,
) -> None:
    response = await client.get("/api/v1/public/portfolios/unknown-slug")

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "PORTFOLIO_NOT_FOUND"


async def test_patch_foreign_case_is_not_found(
    client: AsyncClient,
    db_session: AsyncSession,
    make_order: MakeOrder,
    review_service: ReviewService,
    portfolio_service: PortfolioService,
    make_user: MakeUser,
) -> None:
    order = await reviewed_order(
        db_session, make_order, review_service, owner_id=await make_user("grace@example.com")
    )
    case = await portfolio_service.create_from_review(order.id)
    assert case is not None

    response = await client.patch(f"/api/v1/portfolio/cases/{case.id}", json={"is_public": True})

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "PORTFOLIO_CASE_NOT_FOUND"
    assert case.is_public is False


async def test_owner_lists_private_cases(
    client: AsyncClient,
    db_session: AsyncSession,
    make_order: MakeOrder,
    review_service: ReviewService,
    portfolio_service: PortfolioService,
) -> None:
    case = await make_case(db_session, make_order, review_service, portfolio_service)

    body = (await client.get("/api/v1/portfolio")).json()

    assert [c["id"] for c in body["cases"]] == [str(case.id)]
    assert body["cases"][0]["is_public"] is False
    assert body["is_public"] is False


async def test_processor_is_registered_and_idempotent(
    db_session: AsyncSession,
    make_order: MakeOrder,
    review_service: ReviewService,
) -> None:
    assert PROCESSOR_MAP[CREATE_PORTFOLIO_CASE_JOB] is CreatePortfolioCaseProcessor
    order = await reviewed_order(db_session, make_order, review_service)
    job = Job(type=CREATE_PORTFOLIO_CASE_JOB, input_data={"order_id": str(order.id)})

    first = await CreatePortfolioCaseProcessor(db_session).process(job)
    second = await CreatePortfolioCaseProcessor(db_session).process(job)

    assert first.result_data == second.result_data
    assert "case_id" in first.result_data
