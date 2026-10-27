from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from ipaddress import IPv4Address, IPv6Address

import pytest
from src.modules.delivery.egress_proxy import EgressProxy, StreamPair, open_tcp
from src.modules.delivery.url_guard import UrlGuard, is_public_ip

from tests.unit.delivery.conftest import StubResolver

type Handler = Callable[[asyncio.StreamReader, asyncio.StreamWriter], Awaitable[None]]


def allow_loopback(ip: IPv4Address | IPv6Address) -> bool:
    return ip == IPv4Address("127.0.0.1") or is_public_ip(ip)


class RecordingConnector:
    def __init__(self) -> None:
        self.calls: list[tuple[str, int]] = []

    async def __call__(self, host: str, port: int) -> StreamPair:
        self.calls.append((host, port))
        return await open_tcp(host, port)


@asynccontextmanager
async def upstream_server(handler: Handler) -> AsyncGenerator[int]:
    server = await asyncio.start_server(handler, "127.0.0.1", 0)
    try:
        yield server.sockets[0].getsockname()[1]
    finally:
        server.close()


async def http_upstream(
    received: list[bytes], body: bytes = b"ok"
) -> Callable[[asyncio.StreamReader, asyncio.StreamWriter], Awaitable[None]]:
    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        received.append(await reader.readuntil(b"\r\n\r\n"))
        writer.write(
            b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\nConnection: close\r\n\r\n" % len(body) + body
        )
        await writer.drain()
        writer.close()

    return handle


async def echo(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    while data := await reader.read(1024):
        writer.write(data)
        await writer.drain()
    writer.close()


async def exchange(port: int, request: bytes) -> bytes:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(request)
    await writer.drain()
    try:
        async with asyncio.timeout(5):
            return await reader.read()
    finally:
        writer.close()


def status_of(response: bytes) -> int:
    return int(response.split(b" ", 2)[1])


@pytest.fixture
def resolver() -> StubResolver:
    return StubResolver(
        {
            "site.test": [["127.0.0.1"]],
            "internal.test": [["10.0.0.5"]],
            "rebind.test": [["127.0.0.1"], ["10.0.0.5"]],
        }
    )


@pytest.fixture
def connector() -> RecordingConnector:
    return RecordingConnector()


@pytest.fixture
def blocked() -> list[str]:
    return []


@pytest.fixture
async def proxy(
    resolver: StubResolver, connector: RecordingConnector, blocked: list[str]
) -> AsyncIterator[EgressProxy]:
    guard = UrlGuard(resolver=resolver, ip_policy=allow_loopback)
    async with EgressProxy(guard, connector=connector, on_blocked=blocked.append) as running:
        yield running


async def test_forwards_request_to_vetted_ip_in_origin_form(
    proxy: EgressProxy, connector: RecordingConnector
) -> None:
    received: list[bytes] = []
    async with upstream_server(await http_upstream(received)) as port:
        response = await exchange(
            proxy.port,
            (
                f"GET http://site.test:{port}/path?q=1 HTTP/1.1\r\n"
                f"Host: site.test:{port}\r\n"
                "Proxy-Connection: keep-alive\r\n"
                "Proxy-Authorization: Basic c2VjcmV0\r\n"
                "Connection: keep-alive\r\n"
                "Accept: text/html\r\n\r\n"
            ).encode(),
        )

    assert status_of(response) == 200
    assert response.endswith(b"ok")
    assert connector.calls == [("127.0.0.1", port)]
    [head] = received
    lines = head.decode().split("\r\n")
    assert lines[0] == "GET /path?q=1 HTTP/1.1"
    assert f"Host: site.test:{port}" in lines
    assert "Connection: close" in lines
    assert "Accept: text/html" in lines
    assert not any(line.lower().startswith("proxy-") for line in lines)
    assert "Connection: keep-alive" not in lines


@pytest.mark.parametrize(
    "target",
    [
        "http://internal.test/secret",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.5/",
        "http://[::1]/",
        "http://localhost/",
        "http://unknown.test/",
        "http://user:pw@site.test/",
    ],
)
async def test_rejects_unsafe_targets_without_connecting(
    proxy: EgressProxy, connector: RecordingConnector, blocked: list[str], target: str
) -> None:
    response = await exchange(proxy.port, f"GET {target} HTTP/1.1\r\nHost: x\r\n\r\n".encode())

    assert status_of(response) == 403
    assert connector.calls == []
    assert blocked == [target]


@pytest.mark.parametrize("authority", ["10.0.0.5:443", "internal.test:443", "[::1]:443"])
async def test_connect_to_private_target_is_refused(
    proxy: EgressProxy, connector: RecordingConnector, blocked: list[str], authority: str
) -> None:
    response = await exchange(
        proxy.port, f"CONNECT {authority} HTTP/1.1\r\nHost: {authority}\r\n\r\n".encode()
    )

    assert status_of(response) == 403
    assert connector.calls == []
    assert blocked == [authority]


async def test_connect_tunnels_bytes_to_vetted_ip(
    proxy: EgressProxy, connector: RecordingConnector
) -> None:
    async with upstream_server(echo) as port:
        reader, writer = await asyncio.open_connection("127.0.0.1", proxy.port)
        writer.write(f"CONNECT site.test:{port} HTTP/1.1\r\nHost: site.test\r\n\r\n".encode())
        await writer.drain()
        established = await reader.readuntil(b"\r\n\r\n")
        writer.write(b"ping")
        await writer.drain()
        echoed = await reader.readexactly(4)
        writer.close()

    assert status_of(established) == 200
    assert echoed == b"ping"
    assert connector.calls == [("127.0.0.1", port)]


async def test_every_request_is_resolved_and_checked_again(
    proxy: EgressProxy, connector: RecordingConnector, resolver: StubResolver
) -> None:
    received: list[bytes] = []
    async with upstream_server(await http_upstream(received)) as port:
        request = f"GET http://rebind.test:{port}/ HTTP/1.1\r\nHost: rebind.test\r\n\r\n".encode()
        first = await exchange(proxy.port, request)
        second = await exchange(proxy.port, request)

    assert (status_of(first), status_of(second)) == (200, 403)
    assert connector.calls == [("127.0.0.1", port)]
    assert resolver.calls == ["rebind.test", "rebind.test"]
    assert len(received) == 1


@pytest.mark.parametrize(
    "request_head",
    [
        b"GET / HTTP/1.1\r\nHost: site.test\r\n\r\n",
        b"GET https://site.test/ HTTP/1.1\r\nHost: site.test\r\n\r\n",
        b"GET ftp://site.test/ HTTP/1.1\r\n\r\n",
        b"CONNECT site.test HTTP/1.1\r\n\r\n",
        b"CONNECT site.test:443/x@10.0.0.5 HTTP/1.1\r\n\r\n",
        b"get http://site.test/ HTTP/1.1\r\n\r\n",
        b"GET http://site.test/ SPDY/3\r\n\r\n",
        b"NONSENSE\r\n\r\n",
    ],
)
async def test_rejects_malformed_requests(
    proxy: EgressProxy, connector: RecordingConnector, request_head: bytes
) -> None:
    response = await exchange(proxy.port, request_head)

    assert status_of(response) == 400
    assert connector.calls == []


async def test_rejects_oversized_request_head(
    proxy: EgressProxy, connector: RecordingConnector
) -> None:
    padding = "X-Pad: " + "a" * (80 * 1024)
    response = await exchange(
        proxy.port, f"GET http://site.test/ HTTP/1.1\r\n{padding}\r\n\r\n".encode()
    )

    assert status_of(response) == 400
    assert connector.calls == []


async def test_stops_relaying_after_downstream_byte_budget(resolver: StubResolver) -> None:
    guard = UrlGuard(resolver=resolver, ip_policy=allow_loopback)
    received: list[bytes] = []
    big = b"z" * (1024 * 1024)
    async with (
        upstream_server(await http_upstream(received, big)) as port,
        EgressProxy(guard, max_downstream_bytes=64 * 1024) as small_proxy,
    ):
        request = f"GET http://site.test:{port}/ HTTP/1.1\r\nHost: site.test\r\n\r\n".encode()
        response = await exchange(small_proxy.port, request)
        after_budget = await exchange(small_proxy.port, request)

    assert len(response) < len(big)
    assert status_of(after_budget) == 503


async def test_exit_closes_open_tunnels(resolver: StubResolver) -> None:
    guard = UrlGuard(resolver=resolver, ip_policy=allow_loopback)
    async with upstream_server(echo) as port:
        async with EgressProxy(guard) as running:
            reader, writer = await asyncio.open_connection("127.0.0.1", running.port)
            writer.write(f"CONNECT site.test:{port} HTTP/1.1\r\n\r\n".encode())
            await writer.drain()
            await reader.readuntil(b"\r\n\r\n")

        async with asyncio.timeout(5):
            remainder = await reader.read()
        writer.close()

    assert remainder == b""
