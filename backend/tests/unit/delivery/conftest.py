from __future__ import annotations

import asyncio
import ssl
from collections.abc import Iterable

import httpcore
import pytest
from src.modules.delivery.url_guard import UrlGuard

PUBLIC_IP = "93.184.216.34"
OTHER_PUBLIC_IP = "93.184.216.35"
RESOLVER_SECRET = "10.9.8.7"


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
