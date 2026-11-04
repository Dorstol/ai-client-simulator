from __future__ import annotations

import json
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Coroutine, Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
import src.worker  # noqa: F401  # pyright: ignore[reportUnusedImport]  # registers every processor
from freezegun import freeze_time
from freezegun.api import FrozenDateTimeFactory
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from src.core.config import settings
from src.core.database import get_session
from src.core.jobs.models import Job
from src.core.jobs.processors import PROCESSOR_MAP, BaseProcessor
from src.core.jobs.worker import Worker
from src.core.llm import LLMClient
from src.main import app
from src.modules.chat.client_agent import ClientAgent
from src.modules.chat.processors import ClientReplyProcessor
from src.modules.chat.service import CLIENT_REPLY_JOB, NOTIFY_CLIENT_MESSAGE_JOB
from src.modules.delivery.checker_runner import CheckerRunner
from src.modules.delivery.dependencies import get_url_guard
from src.modules.delivery.schemas import AutoCheckReport, CheckResult
from src.modules.delivery.service import REVIEW_DELIVERY_JOB
from src.modules.delivery.url_guard import UrlGuard
from src.modules.library.models import Difficulty, LibraryOrder, Persona
from src.modules.library.schemas import ChecklistItem, ChecklistKind
from src.modules.notifications.email_sender import EmailSender
from src.modules.notifications.processors import (
    DeadlineReminderProcessor,
    NotifyClientMessageProcessor,
)
from src.modules.orders.service import DEADLINE_REMINDER_JOB
from src.modules.review.processors import ReviewDeliveryProcessor
from src.modules.review.review_agent import ReviewAgent
from src.modules.review.stack_check import RepoInspector
from src.modules.users.dependencies import get_google_client
from src.modules.users.google_client import GoogleClient
from src.modules.users.schemas import GoogleProfile

START = datetime(2026, 11, 2, 9, 0, tzinfo=UTC)
GRACE = timedelta(hours=settings.late_grace_hours)
PATIENCE = timedelta(hours=settings.client_patience_hours)
# Inside the configured bounds, so the agent keeps it as is.
REPLY_DELAY_SECONDS = min(
    max(120, settings.client_reply_min_delay_seconds), settings.client_reply_max_delay_seconds
)
MAX_JOBS_PER_RUN = 50

GOOGLE_PROFILE = GoogleProfile(
    id="google-ada", email="ada@example.com", verified_email=True, name="Ada Lovelace"
)
PROFILE: dict[str, object] = {
    "grade": "junior",
    "specialty": "web_developer",
    "stacks": ["html", "css", "javascript"],
}
PUBLIC_IP = "93.184.216.34"

BUDGET_MIN_CENTS = 10000
BUDGET_MAX_CENTS = 18000
DEADLINE_DAYS = 3
CHANGE_REQUEST = "Could the page also show our opening hours?"
CHECKLIST: list[dict[str, object]] = [
    {
        "id": "site-loads",
        "description": "The page opens without errors.",
        "kind": "auto",
        "scenario": "page_loads",
    },
    {
        "id": "menu-listed",
        "description": "The menu lists the cinnamon roll.",
        "kind": "auto",
        "scenario": "page_has_text",
        "args": {"text": "cinnamon roll"},
    },
    {"id": "warm-copy", "description": "The copy sounds warm and local.", "kind": "ai"},
]

COMMUNICATION_SCORE = 90
REVIEW_TEXT = "Clear questions and an on-time delivery. Thank you!"

type AddLibraryOrder = Callable[..., Coroutine[None, None, LibraryOrder]]
type RunJobs = Callable[[datetime], Coroutine[None, None, int]]


def client_says(text: str, terms: dict[str, object] | None = None) -> str:
    """The JSON reply contract of the client model."""
    return json.dumps({"text": text, "delay_seconds": REPLY_DELAY_SECONDS, "agreed_terms": terms})


def all_auto_checks_pass(url: str, checklist: list[ChecklistItem]) -> AutoCheckReport:
    return AutoCheckReport(
        reachable=True,
        items=[
            CheckResult(id=item.id, passed=True, evidence="ok")
            for item in checklist
            if item.kind is ChecklistKind.AUTO
        ],
        lighthouse=None,
    )


async def resolve_to_public_ip(host: str, port: int) -> list[str]:
    return [PUBLIC_IP]


async def jobs_of(db_session: AsyncSession, job_type: str | None = None) -> list[Job]:
    statement = select(Job).order_by(Job.run_at, Job.created_at)
    if job_type is not None:
        statement = statement.where(Job.type == job_type)
    return list((await db_session.scalars(statement)).all())


class Freelancer:
    """Drives the API the way the frontend does: Google sign-in, bearer token, refresh on 401."""

    def __init__(self, client: AsyncClient) -> None:
        self.client = client
        self.access_token = ""
        self.refresh_token = ""

    async def sign_in(self) -> None:
        response = await self.client.post("/auth/google/callback", json={"code": "google-code"})
        self._keep_tokens(response)

    async def get(self, path: str) -> Response:
        return await self._send("GET", path)

    async def post(self, path: str, body: dict[str, object] | None = None) -> Response:
        return await self._send("POST", path, body)

    async def put(self, path: str, body: dict[str, object]) -> Response:
        return await self._send("PUT", path, body)

    async def patch(self, path: str, body: dict[str, object]) -> Response:
        return await self._send("PATCH", path, body)

    async def anonymous_get(self, path: str) -> Response:
        return await self.client.get(path)

    async def _send(
        self, method: str, path: str, body: dict[str, object] | None = None
    ) -> Response:
        response = await self._attempt(method, path, body)
        if response.status_code == 401:
            # Access tokens outlive no more than an hour of the frozen clock; days pass here.
            refreshed = await self.client.post(
                "/auth/refresh", json={"refresh_token": self.refresh_token}
            )
            self._keep_tokens(refreshed)
            response = await self._attempt(method, path, body)
        return response

    async def _attempt(self, method: str, path: str, body: dict[str, object] | None) -> Response:
        headers = {"Authorization": f"Bearer {self.access_token}"}
        return await self.client.request(method, path, json=body, headers=headers)

    def _keep_tokens(self, response: Response) -> None:
        assert response.status_code == 200, response.text
        tokens = response.json()
        self.access_token = tokens["access_token"]
        self.refresh_token = tokens["refresh_token"]


@pytest.fixture(autouse=True)
def no_real_llm_or_email(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail loudly if any path builds a real Anthropic client or SMTP sender."""

    def refuse() -> LLMClient:
        raise AssertionError("an end-to-end test reached the real LLM client")

    def refuse_email() -> EmailSender:
        raise AssertionError("an end-to-end test reached the real email sender")

    monkeypatch.setattr("src.modules.chat.service.get_llm_client", refuse)
    monkeypatch.setattr("src.modules.review.service.get_llm_client", refuse)
    monkeypatch.setattr("src.modules.notifications.dependencies.get_email_sender", refuse_email)


@pytest.fixture
def clock() -> Iterator[FrozenDateTimeFactory]:
    """One frozen 'now' for the API routes, the processors and the worker."""
    with freeze_time(START) as frozen:
        assert isinstance(frozen, FrozenDateTimeFactory)
        yield frozen


@pytest.fixture
def chat_llm() -> AsyncMock:
    return AsyncMock(spec=LLMClient)


@pytest.fixture
def review_llm() -> AsyncMock:
    mock = AsyncMock(spec=LLMClient)
    mock.complete.return_value = json.dumps(
        {
            "communication_score": COMMUNICATION_SCORE,
            "strengths": ["Asked about the menu before starting"],
            "gaps": ["No preview link before the deadline"],
            "review_text": REVIEW_TEXT,
        }
    )
    return mock


@pytest.fixture
def checker() -> AsyncMock:
    mock = AsyncMock(spec=CheckerRunner)
    mock.run.side_effect = all_auto_checks_pass
    return mock


@pytest.fixture
def inspector() -> AsyncMock:
    mock = AsyncMock(spec=RepoInspector)
    mock.manifest_text.return_value = None
    return mock


@pytest.fixture
def outbox() -> AsyncMock:
    return AsyncMock(spec=EmailSender)


@pytest.fixture
def processors(
    chat_llm: AsyncMock,
    review_llm: AsyncMock,
    checker: AsyncMock,
    inspector: AsyncMock,
    outbox: AsyncMock,
) -> dict[str, type[BaseProcessor]]:
    """The production processors, with only the LLM, the browser checker and email faked."""

    class ClientReply(ClientReplyProcessor):
        def __init__(self, session: AsyncSession) -> None:
            super().__init__(session, agent=ClientAgent(chat_llm))

    class ReviewDelivery(ReviewDeliveryProcessor):
        def __init__(self, session: AsyncSession) -> None:
            super().__init__(
                session, runner=checker, agent=ReviewAgent(review_llm), inspector=inspector
            )

    class NotifyClientMessage(NotifyClientMessageProcessor):
        def __init__(self, session: AsyncSession) -> None:
            super().__init__(session, email_sender=outbox)

    class DeadlineReminder(DeadlineReminderProcessor):
        def __init__(self, session: AsyncSession) -> None:
            super().__init__(session, email_sender=outbox)

    return {
        **PROCESSOR_MAP,
        CLIENT_REPLY_JOB: ClientReply,
        REVIEW_DELIVERY_JOB: ReviewDelivery,
        NOTIFY_CLIENT_MESSAGE_JOB: NotifyClientMessage,
        DEADLINE_REMINDER_JOB: DeadlineReminder,
    }


@pytest.fixture
def run_jobs(
    db_session: AsyncSession,
    clock: FrozenDateTimeFactory,
    processors: dict[str, type[BaseProcessor]],
) -> RunJobs:
    """Move the clock to `at` and let the worker run every job due by then."""

    @asynccontextmanager
    async def test_session() -> AsyncGenerator[AsyncSession]:
        yield db_session

    worker = Worker(test_session, processors=processors)

    async def _run(at: datetime) -> int:
        clock.move_to(at)
        executed = 0
        while await worker.run_once(at):
            executed += 1
            assert executed <= MAX_JOBS_PER_RUN, "the worker never went idle"
        errors = [(job.type, job.error_message) for job in await jobs_of(db_session)]
        assert [error for error in errors if error[1] is not None] == []
        return executed

    return _run


@pytest.fixture
def add_library_order(db_session: AsyncSession) -> AddLibraryOrder:
    async def _add(slug: str, business: str, *, persona: Persona = Persona.POLITE) -> LibraryOrder:
        entry = LibraryOrder(
            slug=slug,
            specialty="web_developer",
            stacks=["html", "css", "javascript"],
            difficulty=Difficulty.EASY,
            budget_min_cents=BUDGET_MIN_CENTS,
            budget_max_cents=BUDGET_MAX_CENTS,
            deadline_days=DEADLINE_DAYS,
            title_template="Landing page for {business}",
            brief_template="We are {business}. We need a one-page site with our menu.",
            placeholders={"business": [business]},
            persona=persona,
            gotchas=["The cinnamon roll is the best seller and must be on the page"],
            checklist=[dict(item) for item in CHECKLIST],
            change_request=CHANGE_REQUEST if persona is Persona.CHANGES_REQUIREMENTS else None,
            active=True,
        )
        db_session.add(entry)
        await db_session.flush()
        return entry

    return _add


@pytest.fixture
async def api(db_session: AsyncSession, clock: FrozenDateTimeFactory) -> AsyncIterator[Freelancer]:
    """The real app over ASGI; only the session, Google and DNS are swapped for test doubles."""

    async def override_session() -> AsyncIterator[AsyncSession]:
        yield db_session

    google = AsyncMock(spec=GoogleClient)
    google.fetch_profile.return_value = GOOGLE_PROFILE
    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_google_client] = lambda: google
    app.dependency_overrides[get_url_guard] = lambda: UrlGuard(resolver=resolve_to_public_ip)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test/api/v1") as client:
            yield Freelancer(client)
    finally:
        app.dependency_overrides.clear()
