from __future__ import annotations

from datetime import datetime, timedelta
from unittest.mock import AsyncMock

from freezegun.api import FrozenDateTimeFactory
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from src.core.jobs.models import JobStatus
from src.modules.chat.service import CLIENT_REPLY_JOB
from src.modules.library.models import LibraryOrder, Persona
from src.modules.lifecycle.templates import CHECK_IN, LOST_TO_COMPETITOR
from src.modules.notifications.models import Notification
from src.modules.orders.service import CLIENT_PATIENCE_JOB
from src.modules.review.service import CREATE_PORTFOLIO_CASE_JOB

from tests.integration.e2e.conftest import (
    BUDGET_MAX_CENTS,
    BUDGET_MIN_CENTS,
    CHANGE_REQUEST,
    CHECKLIST,
    DEADLINE_DAYS,
    GOOGLE_PROFILE,
    GRACE,
    PATIENCE,
    PROFILE,
    REPLY_DELAY_SECONDS,
    REVIEW_TEXT,
    START,
    AddLibraryOrder,
    Freelancer,
    RunJobs,
    client_says,
    jobs_of,
)

PITCH = "Hi! I can build the page in three days, menu included. Does $140 work?"
DEAL = "Deal: $140, three days, the one-page site with the menu."
TERMS: dict[str, object] = {
    "price_cents": (BUDGET_MIN_CENTS + BUDGET_MAX_CENTS) // 2,
    "deadline_days": DEADLINE_DAYS,
    "scope": "One-page site with the menu",
}
SITE_URL = "https://sunrise-bakery.example.net/"
# Full marks: every automatic check passes (50), the fake review LLM scores the chat 90/100
# (27 of 30) and the delivery is on time (20).
ON_TIME_SCORES = {"checklist": 50, "communication": 27, "deadline": 20, "total": 97}


async def status_of(api: Freelancer, order_id: str) -> str:
    response = await api.get(f"/orders/{order_id}")
    assert response.status_code == 200
    status: str = response.json()["status"]
    return status


async def visible(api: Freelancer, order_id: str) -> list[tuple[str, str]]:
    response = await api.get(f"/orders/{order_id}/messages")
    assert response.status_code == 200
    return [(message["role"], message["content"]) for message in response.json()]


async def apply(api: Freelancer, entry: LibraryOrder) -> str:
    response = await api.post("/orders", {"library_order_id": str(entry.id)})
    assert response.status_code == 201, response.text
    order_id: str = response.json()["id"]
    return order_id


async def agree_and_start(
    api: Freelancer,
    clock: FrozenDateTimeFactory,
    run_jobs: RunJobs,
    chat_llm: AsyncMock,
    order_ids: list[str],
) -> datetime:
    """Pitch each order, let the client accept, confirm; returns the shared deadline."""
    asked_at = START + timedelta(minutes=10)
    clock.move_to(asked_at)
    chat_llm.complete.return_value = client_says(DEAL, TERMS)
    for order_id in order_ids:
        assert (await api.post(f"/orders/{order_id}/messages", {"text": PITCH})).status_code == 201
    replied_at = asked_at + timedelta(seconds=REPLY_DELAY_SECONDS)
    await run_jobs(asked_at)
    await run_jobs(replied_at)
    for order_id in order_ids:
        assert await visible(api, order_id) == [("user", PITCH), ("client", DEAL)]
        confirmed = await api.post(f"/orders/{order_id}/confirm")
        assert confirmed.json()["status"] == "in_progress", confirmed.text
    return replied_at + timedelta(days=DEADLINE_DAYS)


async def deliver(api: Freelancer, order_id: str, url: str, declared_stack: str) -> None:
    response = await api.post(
        f"/orders/{order_id}/deliver", {"url": url, "declared_stack": declared_stack}
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "delivered"


async def test_full_path_from_profile_to_public_portfolio(
    api: Freelancer,
    clock: FrozenDateTimeFactory,
    run_jobs: RunJobs,
    add_library_order: AddLibraryOrder,
    db_session: AsyncSession,
    chat_llm: AsyncMock,
    review_llm: AsyncMock,
    checker: AsyncMock,
    outbox: AsyncMock,
) -> None:
    entry = await add_library_order(
        "bakery-landing", "Sunrise Bakery", persona=Persona.CHANGES_REQUIREMENTS
    )
    await api.sign_in()
    me = (await api.get("/auth/me")).json()

    assert (await api.put("/profile", PROFILE)).status_code == 200
    feed = (await api.get("/feed")).json()
    assert [item["library_order_id"] for item in feed] == [str(entry.id)]
    assert feed[0]["simulated"] is True

    applied = await api.post("/orders", {"library_order_id": str(entry.id)})
    assert applied.status_code == 201
    order = applied.json()
    order_id = order["id"]
    assert order["status"] == "applied"
    assert order["title"] == feed[0]["title"] == "Landing page for Sunrise Bakery"
    assert (await api.get("/feed")).json() == []

    # Negotiation: the client accepts in its reply, which only shows up after a delay.
    asked_at = START + timedelta(minutes=10)
    clock.move_to(asked_at)
    chat_llm.complete.return_value = client_says(DEAL, TERMS)
    assert (await api.post(f"/orders/{order_id}/messages", {"text": PITCH})).status_code == 201
    assert await status_of(api, order_id) == "negotiating"

    assert await run_jobs(asked_at) == 1
    [reply_job] = await jobs_of(db_session, CLIENT_REPLY_JOB)
    assert reply_job.status == JobStatus.COMPLETED
    chat_llm.complete.assert_awaited_once()
    system_prompt = chat_llm.complete.await_args.args[0]
    assert PITCH in str(chat_llm.complete.await_args.args[1])
    assert all(str(item["description"]) not in system_prompt for item in CHECKLIST)

    replied_at = asked_at + timedelta(seconds=REPLY_DELAY_SECONDS)
    assert await visible(api, order_id) == [("user", PITCH)]
    clock.move_to(replied_at - timedelta(seconds=1))
    assert await visible(api, order_id) == [("user", PITCH)]
    outbox.send.assert_not_awaited()
    # The deal is not on the order before the client's message saying so can be read.
    assert await run_jobs(replied_at - timedelta(seconds=1)) == 0
    assert await status_of(api, order_id) == "negotiating"
    assert (await api.post(f"/orders/{order_id}/confirm")).status_code == 409
    clock.move_to(replied_at)
    assert await visible(api, order_id) == [("user", PITCH), ("client", DEAL)]
    assert await run_jobs(replied_at) == 2  # the email and the agreed terms
    assert await status_of(api, order_id) == "agreed"
    outbox.send.assert_awaited_once()
    assert outbox.send.await_args.args[0] == GOOGLE_PROFILE.email

    # Agreement: confirming starts the real-time deadline from the agreed number of days.
    agreed = (await api.get(f"/orders/{order_id}")).json()
    assert agreed["status"] == "agreed"
    assert agreed["agreed_price_cents"] == TERMS["price_cents"]
    assert agreed["agreed_deadline_days"] == DEADLINE_DAYS
    confirmed = await api.post(f"/orders/{order_id}/confirm")
    assert confirmed.status_code == 200
    assert confirmed.json()["status"] == "in_progress"
    deadline_at = replied_at + timedelta(days=DEADLINE_DAYS)
    assert datetime.fromisoformat(confirmed.json()["deadline_at"]) == deadline_at

    # Work: days pass; the client asks for a change, checks in and a reminder email goes out.
    delivered_at = deadline_at - timedelta(hours=3)
    await run_jobs(delivered_at)
    assert await status_of(api, order_id) == "in_progress"
    check_in = CHECK_IN["en"].format(deadline=deadline_at.date().isoformat())
    client_lines = {text for role, text in await visible(api, order_id) if role == "client"}
    assert client_lines == {DEAL, CHANGE_REQUEST, check_in}
    assert outbox.send.await_count == 4  # the deal, the change, the check-in, the reminder

    # Delivery and review: one checker run and one review LLM call grade the work.
    clock.move_to(delivered_at)
    await deliver(api, order_id, SITE_URL, "HTML, CSS, JavaScript")
    assert (await api.get(f"/orders/{order_id}/review")).status_code == 404
    await run_jobs(delivered_at)
    checker.run.assert_awaited_once()
    assert checker.run.await_args.args[0] == SITE_URL
    review_llm.complete.assert_awaited_once()
    assert await status_of(api, order_id) == "reviewed"
    review = (await api.get(f"/orders/{order_id}/review")).json()
    assert {key: review[key] for key in ON_TIME_SCORES} == ON_TIME_SCORES
    assert review["fail_reason"] is None
    assert review["review_text"] == REVIEW_TEXT

    # Portfolio: the case is private until the owner publishes it.
    portfolio = (await api.get("/portfolio")).json()
    [case] = portfolio["cases"]
    assert (case["order_id"], case["url"], case["total"]) == (order_id, SITE_URL, 97)
    assert case["is_public"] is False and portfolio["is_public"] is False
    public_path = f"/public/portfolios/{portfolio['slug']}"
    assert (await api.anonymous_get(public_path)).status_code == 404

    published = await api.patch(f"/portfolio/cases/{case['id']}", {"is_public": True})
    assert published.status_code == 200
    public = await api.anonymous_get(public_path)
    assert public.status_code == 200
    assert public.json()["simulated"] is True
    [public_case] = public.json()["cases"]
    assert (public_case["title"], public_case["total"]) == ("Landing page for Sunrise Bakery", 97)
    for private in (me["email"], me["id"], order_id, case["id"]):
        assert private not in public.text

    # Later lifecycle jobs leave the finished order alone, and nothing is left queued.
    await run_jobs(deadline_at + GRACE)
    assert await status_of(api, order_id) == "reviewed"
    assert {job.status for job in await jobs_of(db_session)} == {JobStatus.COMPLETED}


async def test_full_path_overdue_and_stack_mismatch_fails_order(
    api: Freelancer,
    clock: FrozenDateTimeFactory,
    run_jobs: RunJobs,
    add_library_order: AddLibraryOrder,
    db_session: AsyncSession,
    chat_llm: AsyncMock,
) -> None:
    shipped = await add_library_order("bakery-landing", "Sunrise Bakery")
    mismatched = await add_library_order("gym-landing", "Iron Gym")
    abandoned = await add_library_order("florist-landing", "Bloom Florist")
    await api.sign_in()
    assert (await api.put("/profile", PROFILE)).status_code == 200
    shipped_id, mismatched_id, abandoned_id = [
        await apply(api, entry) for entry in (shipped, mismatched, abandoned)
    ]
    deadline_at = await agree_and_start(
        api, clock, run_jobs, chat_llm, [shipped_id, mismatched_id, abandoned_id]
    )

    # One order passes and is published, so there is a public page to look at.
    on_time = deadline_at - timedelta(hours=1)
    clock.move_to(on_time)
    await deliver(api, shipped_id, "https://sunrise-bakery.example.net/", "html, css")
    await run_jobs(on_time)
    assert await status_of(api, shipped_id) == "reviewed"
    [case] = (await api.get("/portfolio")).json()["cases"]
    assert (await api.patch(f"/portfolio/cases/{case['id']}", {"is_public": True})).is_success

    # Late but inside the grace window, and in a stack the client never asked for.
    late = deadline_at + timedelta(hours=1)
    clock.move_to(late)
    await deliver(api, mismatched_id, "https://iron-gym.example.net/", "Python, Django")
    await run_jobs(late)
    failed = (await api.get(f"/orders/{mismatched_id}")).json()
    assert (failed["status"], failed["fail_reason"]) == ("failed", "stack_mismatch")
    review = (await api.get(f"/orders/{mismatched_id}/review")).json()
    assert review["fail_reason"] == "stack_mismatch"
    assert review["total"] == 0
    assert review["checklist"] == 50  # every check passed, the stack alone zeroes the total
    assert 0 < review["deadline"] < 20  # lateness inside the grace window costs points

    # Never delivered: the window closes at deadline + grace and the order expires.
    closed = deadline_at + GRACE + timedelta(seconds=1)
    clock.move_to(closed)
    refused = await api.post(
        f"/orders/{abandoned_id}/deliver",
        {"url": "https://bloom-florist.example.net/", "declared_stack": "html"},
    )
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "DELIVERY_WINDOW_CLOSED"
    assert await status_of(api, abandoned_id) == "in_progress"
    await run_jobs(closed)
    abandoned = (await api.get(f"/orders/{abandoned_id}")).json()
    assert (abandoned["status"], abandoned["fail_reason"]) == ("expired", "expired")
    assert (await api.get(f"/orders/{abandoned_id}/review")).status_code == 404

    # Only the order that passed reached the portfolio and the public page.
    [case_job] = await jobs_of(db_session, CREATE_PORTFOLIO_CASE_JOB)
    assert case_job.input_data == {"order_id": shipped_id}
    portfolio = (await api.get("/portfolio")).json()
    assert [c["order_id"] for c in portfolio["cases"]] == [shipped_id]
    public = await api.anonymous_get(f"/public/portfolios/{portfolio['slug']}")
    assert [c["title"] for c in public.json()["cases"]] == ["Landing page for Sunrise Bakery"]
    assert "Iron Gym" not in public.text and "Bloom Florist" not in public.text


async def test_user_silent_after_apply_loses_order_to_competitor(
    api: Freelancer,
    run_jobs: RunJobs,
    add_library_order: AddLibraryOrder,
    db_session: AsyncSession,
    chat_llm: AsyncMock,
    review_llm: AsyncMock,
    checker: AsyncMock,
    outbox: AsyncMock,
) -> None:
    entry = await add_library_order("bakery-landing", "Sunrise Bakery")
    await api.sign_in()
    assert (await api.put("/profile", PROFILE)).status_code == 200
    order_id = await apply(api, entry)
    patience_ends = START + PATIENCE

    assert await run_jobs(patience_ends - timedelta(seconds=1)) == 0
    assert await status_of(api, order_id) == "applied"

    assert await run_jobs(patience_ends) == 1
    lost = (await api.get(f"/orders/{order_id}")).json()
    assert (lost["status"], lost["fail_reason"]) == ("failed", "lost_to_competitor")
    assert await visible(api, order_id) == [("system", LOST_TO_COMPETITOR["en"])]

    # Nothing else happens: no client, no review, no portfolio, no email.
    assert await run_jobs(patience_ends + timedelta(days=7)) == 0
    jobs = await jobs_of(db_session)
    assert [(job.type, job.status) for job in jobs] == [(CLIENT_PATIENCE_JOB, JobStatus.COMPLETED)]
    chat_llm.complete.assert_not_awaited()
    review_llm.complete.assert_not_awaited()
    checker.run.assert_not_awaited()
    outbox.send.assert_not_awaited()
    assert await db_session.scalar(select(func.count()).select_from(Notification)) == 0
    assert (await api.get(f"/orders/{order_id}/review")).status_code == 404
    assert (await api.get("/portfolio")).json() == {"slug": None, "is_public": False, "cases": []}
    too_late = await api.post(f"/orders/{order_id}/messages", {"text": "Still interested!"})
    assert too_late.status_code == 409
    assert too_late.json()["detail"]["code"] == "CHAT_CLOSED"
