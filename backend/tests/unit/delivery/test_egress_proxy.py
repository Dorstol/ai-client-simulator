from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from ipaddress import IPv4Address, IPv6Address

import pytest
from src.modules.delivery.egress_proxy import (
    MAX_BLOCKED_HOSTS,
    MAX_HOST_CHARS,
    BlockedRequests,
    EgressProxy,
    StreamPair,
    open_tcp,
)
from src.modules.delivery.url_guard import UrlGuard, is_public_ip

from tests.unit.delivery.conftest import StubResolver

type Handler = Callable[[asyncio.StreamReader, asyncio.StreamWriter], Awaitable[None]]

TLS_CLIENT_HELLO_START = b"\x16\x03\x01\x02\x00\x01\x00\x01\xfc\x03\x03"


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


def http_handler(received: list[bytes], body: bytes = b"ok") -> Handler:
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


async def connect_head(port: int, request: bytes) -> bytes:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(request)
    await writer.drain()
    try:
        async with asyncio.timeout(5):
            return await reader.readuntil(b"\r\n\r\n")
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
            "own-ip.test": [["127.0.0.1"], ["93.184.216.99"]],
            "wireserver.test": [["127.0.0.1"], ["168.63.129.16"]],
        }
    )


@pytest.fixture
def connector() -> RecordingConnector:
    return RecordingConnector()


@pytest.fixture
def received() -> list[bytes]:
    return []


@pytest.fixture
async def http_port(received: list[bytes]) -> AsyncIterator[int]:
    async with upstream_server(http_handler(received)) as port:
        yield port


@pytest.fixture
async def echo_port() -> AsyncIterator[int]:
    async with upstream_server(echo) as port:
        yield port


@pytest.fixture
async def proxy(
    resolver: StubResolver, connector: RecordingConnector, http_port: int, echo_port: int
) -> AsyncIterator[EgressProxy]:
    guard = UrlGuard(
        resolver=resolver,
        ip_policy=allow_loopback,
        allowed_ports=frozenset({80, 443, http_port, echo_port}),
    )
    async with EgressProxy(guard, connector=connector) as running:
        yield running


async def test_forwards_request_to_vetted_ip_in_origin_form(
    proxy: EgressProxy, connector: RecordingConnector, http_port: int, received: list[bytes]
) -> None:
    response = await exchange(
        proxy.port,
        (
            f"GET http://site.test:{http_port}/path?q=1 HTTP/1.1\r\n"
            f"Host: site.test:{http_port}\r\n"
            "Proxy-Connection: keep-alive\r\n"
            "Proxy-Authorization: Basic c2VjcmV0\r\n"
            "Connection: keep-alive\r\n"
            "Accept: text/html\r\n\r\n"
        ).encode(),
    )

    assert status_of(response) == 200
    assert response.endswith(b"ok")
    assert connector.calls == [("127.0.0.1", http_port)]
    [head] = received
    lines = head.decode().split("\r\n")
    assert lines[0] == "GET /path?q=1 HTTP/1.1"
    assert f"Host: site.test:{http_port}" in lines
    assert "Connection: close" in lines
    assert "Accept: text/html" in lines
    assert not any(line.lower().startswith("proxy-") for line in lines)
    assert "Connection: keep-alive" not in lines


@pytest.mark.parametrize(
    ("target", "host"),
    [
        ("http://internal.test/secret", "internal.test"),
        ("http://169.254.169.254/latest/meta-data/", "169.254.169.254"),
        ("http://168.63.129.16/machine?comp=goalstate", "168.63.129.16"),
        ("http://10.0.0.5/", "10.0.0.5"),
        ("http://[::1]/", "::1"),
        ("http://localhost/", "localhost"),
        ("http://unknown.test/", "unknown.test"),
        ("http://user:pw@site.test/", "site.test"),
    ],
)
async def test_rejects_unsafe_targets_without_connecting(
    proxy: EgressProxy, connector: RecordingConnector, target: str, host: str
) -> None:
    response = await exchange(proxy.port, f"GET {target} HTTP/1.1\r\nHost: x\r\n\r\n".encode())

    assert status_of(response) == 403
    assert connector.calls == []
    assert proxy.blocked.count == 1
    assert proxy.blocked.hosts == {host}


@pytest.mark.parametrize(
    "authority", ["10.0.0.5:443", "internal.test:443", "[::1]:443", "168.63.129.16:443"]
)
async def test_connect_to_private_target_is_refused(
    proxy: EgressProxy, connector: RecordingConnector, authority: str
) -> None:
    response = await exchange(
        proxy.port, f"CONNECT {authority} HTTP/1.1\r\nHost: {authority}\r\n\r\n".encode()
    )

    assert status_of(response) == 403
    assert connector.calls == []
    assert proxy.blocked.count == 1


@pytest.mark.parametrize("port", [8080, 2375, 22, 25, 5433, 6379])
async def test_refuses_ports_other_than_80_and_443(
    connector: RecordingConnector, port: int
) -> None:
    guard = UrlGuard(resolver=StubResolver.static({"public.test": ["93.184.216.34"]}))
    async with EgressProxy(guard, connector=connector) as strict_proxy:
        connect = await exchange(
            strict_proxy.port, f"CONNECT public.test:{port} HTTP/1.1\r\n\r\n".encode()
        )
        plain = await exchange(
            strict_proxy.port,
            f"GET http://public.test:{port}/ HTTP/1.1\r\nHost: public.test\r\n\r\n".encode(),
        )
        literal = await exchange(
            strict_proxy.port, f"CONNECT 93.184.216.34:{port} HTTP/1.1\r\n\r\n".encode()
        )

    assert (status_of(connect), status_of(plain), status_of(literal)) == (403, 403, 403)
    assert connector.calls == []
    assert strict_proxy.blocked.count == 3


async def test_connect_tunnels_bytes_to_vetted_ip(
    proxy: EgressProxy, connector: RecordingConnector, echo_port: int
) -> None:
    reader, writer = await asyncio.open_connection("127.0.0.1", proxy.port)
    writer.write(f"CONNECT site.test:{echo_port} HTTP/1.1\r\nHost: site.test\r\n\r\n".encode())
    await writer.drain()
    established = await reader.readuntil(b"\r\n\r\n")
    writer.write(TLS_CLIENT_HELLO_START)
    await writer.drain()
    echoed = await reader.readexactly(len(TLS_CLIENT_HELLO_START))
    writer.close()

    assert status_of(established) == 200
    assert echoed == TLS_CLIENT_HELLO_START
    assert connector.calls == [("127.0.0.1", echo_port)]
    assert proxy.blocked.count == 0


async def test_connect_tunnel_refuses_plaintext_such_as_a_websocket_handshake(
    resolver: StubResolver,
) -> None:
    # Chrome tunnels every WebSocket through CONNECT, ws:// in plaintext; https and wss start
    # with a TLS record. Workers open sockets too, and no page script can stop them.
    upstream_bytes: list[bytes] = []
    done = asyncio.Event()

    async def record(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        upstream_bytes.append(await reader.read())
        writer.close()
        done.set()

    async with upstream_server(record) as port:
        guard = UrlGuard(
            resolver=resolver, ip_policy=allow_loopback, allowed_ports=frozenset({port})
        )
        async with EgressProxy(guard) as running:
            reader, writer = await asyncio.open_connection("127.0.0.1", running.port)
            writer.write(f"CONNECT site.test:{port} HTTP/1.1\r\n\r\n".encode())
            await writer.drain()
            established = await reader.readuntil(b"\r\n\r\n")
            writer.write(
                b"GET /socket HTTP/1.1\r\nHost: site.test\r\nUpgrade: websocket\r\n"
                b"Connection: Upgrade\r\n\r\n"
            )
            await writer.drain()
            async with asyncio.timeout(5):
                remainder = await reader.read()
                await done.wait()
            writer.close()

    assert status_of(established) == 200
    assert remainder == b""
    assert upstream_bytes == [b""]
    assert running.blocked.count == 1
    assert running.blocked.hosts == {"site.test"}


@pytest.mark.parametrize("host", ["rebind.test", "own-ip.test", "wireserver.test"])
async def test_a_hostname_keeps_its_first_vetted_address_for_the_proxy_lifetime(
    proxy: EgressProxy,
    connector: RecordingConnector,
    resolver: StubResolver,
    http_port: int,
    echo_port: int,
    received: list[bytes],
    host: str,
) -> None:
    # The resolver answers 127.0.0.1 first and a different address (private, the host's own
    # public-looking IP, or Azure WireServer) on every later lookup; it is never asked again.
    request = f"GET http://{host}:{http_port}/ HTTP/1.1\r\nHost: {host}\r\n\r\n".encode()
    first = await exchange(proxy.port, request)
    second = await exchange(proxy.port, request)
    tunnel = await connect_head(proxy.port, f"CONNECT {host}:{echo_port} HTTP/1.1\r\n\r\n".encode())

    assert (status_of(first), status_of(second), status_of(tunnel)) == (200, 200, 200)
    assert connector.calls == [
        ("127.0.0.1", http_port),
        ("127.0.0.1", http_port),
        ("127.0.0.1", echo_port),
    ]
    assert resolver.calls == [host]
    assert len(received) == 2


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
    received: list[bytes] = []
    big = b"z" * (1024 * 1024)
    async with upstream_server(http_handler(received, big)) as port:
        guard = UrlGuard(
            resolver=resolver, ip_policy=allow_loopback, allowed_ports=frozenset({port})
        )
        async with EgressProxy(guard, max_downstream_bytes=64 * 1024) as small_proxy:
            request = f"GET http://site.test:{port}/ HTTP/1.1\r\nHost: site.test\r\n\r\n".encode()
            response = await exchange(small_proxy.port, request)
            after_budget = await exchange(small_proxy.port, request)

    assert len(response) < len(big)
    assert status_of(after_budget) == 503


async def test_exit_closes_open_tunnels(resolver: StubResolver, echo_port: int) -> None:
    guard = UrlGuard(
        resolver=resolver, ip_policy=allow_loopback, allowed_ports=frozenset({echo_port})
    )
    async with EgressProxy(guard) as running:
        reader, writer = await asyncio.open_connection("127.0.0.1", running.port)
        writer.write(f"CONNECT site.test:{echo_port} HTTP/1.1\r\n\r\n".encode())
        await writer.drain()
        await reader.readuntil(b"\r\n\r\n")

    async with asyncio.timeout(5):
        remainder = await reader.read()
    writer.close()

    assert remainder == b""


def test_blocked_requests_keep_a_count_and_at_most_five_short_hosts() -> None:
    seen: list[str] = []
    blocked = BlockedRequests(seen.append)
    long_label = "a" * 300
    huge_path = "p" * (1024 * 1024)

    for index in range(2000):
        blocked.record(f"http://10.0.{index // 256}.{index % 256}/{huge_path}?{index}")
    blocked.record(f"http://{long_label}.example/{huge_path}")
    blocked.record("ws://127.0.0.1:9/socket")
    blocked.record("[::1]:443")

    assert blocked.count == 2003
    assert len(blocked.hosts) == MAX_BLOCKED_HOSTS == 5
    assert all(len(host) <= MAX_HOST_CHARS == 253 for host in blocked.hosts)
    assert len(seen) == 2003
    assert all(len(host) <= MAX_HOST_CHARS for host in seen)
    assert seen[-3:] == [(long_label + ".example")[:253], "127.0.0.1", "::1"]
