from __future__ import annotations

import asyncio
import os
import resource
import ssl
import sys
import uuid
from collections.abc import Callable, Coroutine, Iterable
from datetime import UTC, datetime

import httpcore
import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from src.core.jobs.repository import JobRepository
from src.core.jobs.service import JobService
from src.modules.delivery.service import DeliveryService
from src.modules.delivery.url_guard import UrlGuard
from src.modules.library.models import Persona
from src.modules.library.repository import LibraryRepository
from src.modules.library.service import LibraryService
from src.modules.orders.models import Order, OrderStatus
from src.modules.orders.repository import OrderRepository
from src.modules.orders.service import OrderService
from src.modules.profiles.models import Grade, Specialty
from src.modules.profiles.repository import ProfileRepository
from src.modules.profiles.schemas import ProfileUpdate
from src.modules.profiles.service import ProfileService
from src.modules.subscriptions.repository import SubscriptionRepository
from src.modules.subscriptions.service import QuotaService
from src.modules.users.repository import UserRepository

from tests.unit.chat.conftest import make_library_entry

NOW = datetime(2026, 10, 26, 12, 0, tzinfo=UTC)
SITE_URL = "https://site.example/"
PUBLIC_IP = "93.184.216.34"
OTHER_PUBLIC_IP = "93.184.216.35"
RESOLVER_SECRET = "10.9.8.7"

type MakeOrder = Callable[..., Coroutine[None, None, Order]]
type MakeUser = Callable[..., Coroutine[None, None, uuid.UUID]]

# Pages under test build 30 MB values in the browser. When such a value reaches this process
# (Playwright parses every protocol message here), peak RSS grows by about 2 GB, far above any
# earlier peak of the test run; when it stays in the browser, growth is well under 1 MB.
RSS_GROWTH_LIMIT_BYTES = 8 * 1024 * 1024
# Checks spawned by tests keep Chromium's sandbox on unless the machine cannot start it (for
# example a container without user namespaces); the production default is never changed.
CHROMIUM_SANDBOX_FOR_TESTS = os.environ.get("CHECKER_TEST_CHROMIUM_SANDBOX", "true") != "false"


def peak_rss_bytes() -> int:
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    # ru_maxrss is in bytes on macOS and in KiB on Linux.
    return peak if sys.platform == "darwin" else peak * 1024


class StubResolver:
    """Answers from a table; a host with several answers returns them in order (last repeats)."""

    def __init__(self, answers: dict[str, list[list[str]]]) -> None:
        self.answers = {host: list(sequence) for host, sequence in answers.items()}
        self.calls: list[str] = []

    @classmethod
    def static(cls, records: dict[str, list[str]]) -> StubResolver:
        return cls({host: [ips] for host, ips in records.items()})

    async def __call__(self, host: str, port: int) -> list[str]:
        self.calls.append(host)
        sequence = self.answers.get(host)
        if not sequence:
            raise OSError(f"lookup of {host} failed at resolver {RESOLVER_SECRET}")
        return sequence.pop(0) if len(sequence) > 1 else sequence[0]


class RecordingStream(httpcore.AsyncMockStream):
    def __init__(self, chunks: list[bytes], *, hang: bool = False) -> None:
        super().__init__(chunks)
        self.chunks = chunks
        self.hang = hang
        self.written = bytearray()
        self.tls_server_hostname: str | None = None

    async def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
        if self.hang:
            await asyncio.sleep(3600)
        return await super().read(max_bytes, timeout)

    async def write(self, buffer: bytes, timeout: float | None = None) -> None:
        self.written += buffer

    async def start_tls(
        self,
        ssl_context: ssl.SSLContext,
        server_hostname: str | None = None,
        timeout: float | None = None,
    ) -> httpcore.AsyncNetworkStream:
        self.tls_server_hostname = server_hostname
        return self


class RecordingBackend(httpcore.AsyncNetworkBackend):
    """Fake network: records every TCP connect and serves one canned response per connection."""

    def __init__(self, responses: Iterable[list[bytes]] = (), *, hang: bool = False) -> None:
        self.responses = list(responses)
        self.hang = hang
        self.connects: list[tuple[str, int]] = []
        self.streams: list[RecordingStream] = []

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        self.connects.append((host, port))
        stream = RecordingStream(self.responses.pop(0) if self.responses else [], hang=self.hang)
        self.streams.append(stream)
        return stream

    async def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        raise AssertionError("unix sockets must never be used")

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds)


def http_response(
    status: int = 200,
    *,
    headers: dict[str, str] | None = None,
    body: bytes = b"",
    chunks: list[bytes] | None = None,
) -> list[bytes]:
    all_headers = {"Content-Type": "text/html; charset=utf-8", **(headers or {})}
    if chunks is None:
        all_headers.setdefault("Content-Length", str(len(body)))
    else:
        all_headers["Connection"] = "close"
    head = f"HTTP/1.1 {status} Status\r\n" + "".join(
        f"{name}: {value}\r\n" for name, value in all_headers.items()
    )
    first = head.encode("latin-1") + b"\r\n"
    if chunks is None:
        return [first + body]
    return [first, *chunks]


def redirect(location: str, status: int = 302) -> list[bytes]:
    return http_response(status, headers={"Location": location})


@pytest.fixture
def resolver() -> StubResolver:
    return StubResolver.static(
        {
            "site.example": [PUBLIC_IP],
            "other.example": [OTHER_PUBLIC_IP],
            "internal.example": ["10.0.0.5"],
            "mixed.example": [PUBLIC_IP, "10.0.0.1"],
            "metadata.example": ["169.254.169.254"],
            "v6private.example": ["fd00::1"],
            "mapped.example": ["::ffff:127.0.0.1"],
            "empty.example": [],
        }
    )


@pytest.fixture
def guard(resolver: StubResolver) -> UrlGuard:
    return UrlGuard(resolver=resolver)


@pytest.fixture
def job_service(db_session: AsyncSession) -> JobService:
    return JobService(db_session, JobRepository(db_session))


@pytest.fixture
def library_service(db_session: AsyncSession) -> LibraryService:
    return LibraryService(db_session, LibraryRepository(db_session))


@pytest.fixture
def profile_service(db_session: AsyncSession) -> ProfileService:
    return ProfileService(db_session, ProfileRepository(db_session))


@pytest.fixture
def order_service(
    db_session: AsyncSession,
    library_service: LibraryService,
    profile_service: ProfileService,
    job_service: JobService,
) -> OrderService:
    return OrderService(
        db_session,
        OrderRepository(db_session),
        library_service,
        profile_service,
        job_service,
        QuotaService(db_session, SubscriptionRepository(db_session)),
    )


@pytest.fixture
def delivery_service(
    db_session: AsyncSession, order_service: OrderService, job_service: JobService, guard: UrlGuard
) -> DeliveryService:
    return DeliveryService(db_session, order_service, job_service, guard)


@pytest.fixture
def make_user(db_session: AsyncSession, profile_service: ProfileService) -> MakeUser:
    async def _make(email: str = "ada@example.com") -> uuid.UUID:
        user = await UserRepository(db_session).upsert_by_email(email, "Ada", None, email)
        await profile_service.upsert(
            user.id,
            ProfileUpdate(grade=Grade.JUNIOR, specialty=Specialty.WEB_DEVELOPER, stacks=["html"]),
        )
        return user.id

    return _make


@pytest.fixture
async def user_id(make_user: MakeUser) -> uuid.UUID:
    return await make_user()


@pytest.fixture
def make_order(
    db_session: AsyncSession, order_service: OrderService, user_id: uuid.UUID
) -> MakeOrder:
    async def _make(
        status: OrderStatus = OrderStatus.IN_PROGRESS,
        *,
        owner: uuid.UUID | None = None,
        now: datetime = NOW,
        days: int = 4,
        slug: str = "bakery-landing",
    ) -> Order:
        owner_id = owner or user_id
        entry = make_library_entry(Persona.POLITE, slug=slug)
        db_session.add(entry)
        await db_session.flush()
        order = await order_service.apply(owner_id, entry.id, now=now)
        if status == OrderStatus.APPLIED:
            return order
        order = await order_service.transition(order.id, OrderStatus.NEGOTIATING)
        if status == OrderStatus.NEGOTIATING:
            return order
        order = await order_service.record_terms(
            order.id, owner_id, price_cents=15000, deadline_days=days, scope="Landing"
        )
        if status == OrderStatus.AGREED:
            return order
        order = await order_service.confirm_agreement(order.id, owner_id, now=now)
        if status == OrderStatus.IN_PROGRESS:
            return order
        return await order_service.transition(order.id, status)

    return _make
