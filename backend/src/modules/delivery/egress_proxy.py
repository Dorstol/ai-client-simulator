from __future__ import annotations

import asyncio
import contextlib
import logging
import re
from collections.abc import Awaitable, Callable
from types import TracebackType
from typing import Self
from urllib.parse import urlsplit

from beartype import beartype

from src.modules.delivery.exceptions import UnsafeUrl
from src.modules.delivery.url_guard import UrlGuard

logger = logging.getLogger(__name__)

StreamPair = tuple[asyncio.StreamReader, asyncio.StreamWriter]
Connector = Callable[[str, int], Awaitable[StreamPair]]
BlockedHook = Callable[[str], None]

HEAD_LIMIT_BYTES = 64 * 1024
HEAD_TIMEOUT_SECONDS = 10.0
CONNECT_TIMEOUT_SECONDS = 10.0
IDLE_TIMEOUT_SECONDS = 30.0
SHUTDOWN_TIMEOUT_SECONDS = 5.0
CHUNK_BYTES = 64 * 1024
MAX_CONNECTIONS = 64
MAX_DOWNSTREAM_BYTES = 64 * 1024 * 1024
MAX_BLOCKED_HOSTS = 5
MAX_HOST_CHARS = 253
MAX_PARSED_TARGET_CHARS = 4096
# Chrome sends plain http:// to the proxy in absolute form and tunnels https://, wss:// and also
# plaintext ws:// through CONNECT. A tunnel must therefore open with a TLS handshake record, which
# refuses ws:// from any browser context, including workers that page init scripts never reach.
TLS_HANDSHAKE_RECORD = b"\x16"
ESTABLISHED = b"HTTP/1.1 200 Connection Established\r\n\r\n"

METHOD = re.compile(r"[A-Z]{1,16}")
VERSION = re.compile(r"HTTP/1\.[01]")
CONNECT_AUTHORITY = re.compile(r"(?:\[[0-9A-Fa-f:.]+\]|[^\s/?#@\\\[\]:]+):[0-9]{1,5}")
HOP_BY_HOP_HEADERS = frozenset(
    {
        "connection",
        "host",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "proxy-connection",
        "te",
        "trailer",
        "upgrade",
    }
)
REASONS = {400: "Bad Request", 403: "Forbidden", 502: "Bad Gateway", 503: "Service Unavailable"}


@beartype
async def open_tcp(host: str, port: int) -> StreamPair:
    return await asyncio.open_connection(host, port)


class _BadRequest(Exception):
    pass


def blocked_host(target: str) -> str:
    # Only a bounded prefix is parsed: a hostile page can send URLs of up to 2 MB.
    head = target[:MAX_PARSED_TARGET_CHARS]
    try:
        host = urlsplit(head if "://" in head else f"//{head}").hostname
    except ValueError:
        host = None
    return (host or "?")[:MAX_HOST_CHARS]


@beartype
class BlockedRequests:
    """Bounded record of refused requests for one check: a count and at most five hosts."""

    def __init__(self, on_blocked: BlockedHook | None = None) -> None:
        self.count = 0
        self.hosts: set[str] = set()
        self._on_blocked = on_blocked

    def record(self, target: str) -> None:
        self.count += 1
        host = blocked_host(target)
        if len(self.hosts) < MAX_BLOCKED_HOSTS:
            self.hosts.add(host)
        if self._on_blocked is not None:
            self._on_blocked(host)


@beartype
class EgressProxy:
    """Loopback HTTP proxy that every checker browser must send its traffic through.

    It is the only enforcement point (page routes would copy every request body into the worker
    and never see redirect hops): each request, redirect hop and CONNECT tunnel is validated by
    the UrlGuard, the upstream socket is opened to a vetted address, and a tunnel must carry TLS.
    Request bodies are relayed in chunks and never buffered. A proxy lives for one check
    and resolves each hostname once, so every later connection to that hostname reuses the same
    vetted addresses and a rebinding DNS answer cannot change the target mid-check.
    """

    def __init__(
        self,
        guard: UrlGuard,
        *,
        connector: Connector = open_tcp,
        blocked: BlockedRequests | None = None,
        max_connections: int = MAX_CONNECTIONS,
        max_downstream_bytes: int = MAX_DOWNSTREAM_BYTES,
    ) -> None:
        self._guard = guard.with_stable_dns()
        self._connector = connector
        self.blocked = blocked if blocked is not None else BlockedRequests()
        self._max_connections = max_connections
        self._max_downstream_bytes = max_downstream_bytes
        self._downstream_bytes = 0
        self._server: asyncio.Server | None = None
        self._tasks: set[asyncio.Task[None]] = set()
        self._writers: set[asyncio.StreamWriter] = set()
        self.port = 0

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    async def __aenter__(self) -> Self:
        self._server = await asyncio.start_server(
            self._handle, host="127.0.0.1", port=0, limit=HEAD_LIMIT_BYTES
        )
        self.port = int(self._server.sockets[0].getsockname()[1])
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        server, self._server = self._server, None
        if server is None:
            return
        server.close()
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        for writer in list(self._writers):
            writer.close()
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(SHUTDOWN_TIMEOUT_SECONDS):
                await server.wait_closed()

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        if task is not None:
            self._tasks.add(task)
        self._writers.add(writer)
        try:
            await self._serve(reader, writer)
        except _BadRequest:
            await _reply(writer, 400)
            await _discard_input(reader, writer)
        except (ConnectionError, TimeoutError, OSError):
            pass
        except Exception:
            logger.exception("Egress proxy connection failed unexpectedly")
        finally:
            self._writers.discard(writer)
            if task is not None:
                self._tasks.discard(task)
            writer.close()

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if (
            len(self._writers) > self._max_connections
            or self._downstream_bytes >= self._max_downstream_bytes
        ):
            await _reply(writer, 503)
            await _discard_input(reader, writer)
            return
        try:
            async with asyncio.timeout(HEAD_TIMEOUT_SECONDS):
                head = await reader.readuntil(b"\r\n\r\n")
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, TimeoutError):
            raise _BadRequest() from None
        request_line, *header_lines = head[:-4].decode("latin-1").split("\r\n")
        parts = request_line.split(" ")
        if len(parts) != 3 or not METHOD.fullmatch(parts[0]) or not VERSION.fullmatch(parts[2]):
            raise _BadRequest()
        method, target, version = parts
        if method == "CONNECT":
            await self._tunnel(target, reader, writer)
        else:
            await self._forward(method, target, version, header_lines, reader, writer)

    async def _tunnel(
        self, authority: str, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        if not CONNECT_AUTHORITY.fullmatch(authority):
            raise _BadRequest()
        upstream = await self._open(f"https://{authority}/", authority, writer)
        if upstream is None:
            return
        upstream_reader, upstream_writer = upstream
        try:
            writer.write(ESTABLISHED)
            await writer.drain()
            if not await self._opens_with_tls(reader, authority):
                return
            upstream_writer.write(TLS_HANDSHAKE_RECORD)
            await self._relay(reader, writer, upstream_reader, upstream_writer)
        finally:
            upstream_writer.close()

    async def _opens_with_tls(self, reader: asyncio.StreamReader, authority: str) -> bool:
        try:
            async with asyncio.timeout(HEAD_TIMEOUT_SECONDS):
                first = await reader.readexactly(1)
        except (asyncio.IncompleteReadError, TimeoutError):
            return False
        if first == TLS_HANDSHAKE_RECORD:
            return True
        self.blocked.record(authority)
        return False

    async def _forward(
        self,
        method: str,
        target: str,
        version: str,
        header_lines: list[str],
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        if not target.startswith("http://"):
            raise _BadRequest()
        try:
            netloc = urlsplit(target).netloc
        except ValueError:
            raise _BadRequest() from None
        upstream = await self._open(target, target, writer)
        if upstream is None:
            return
        origin_form = target[len("http://") + len(netloc) :] or "/"
        if not origin_form.startswith("/"):
            origin_form = "/" + origin_form
        kept = [
            line
            for line in header_lines
            if line and line.split(":", 1)[0].strip().lower() not in HOP_BY_HOP_HEADERS
        ]
        head = "\r\n".join(
            [f"{method} {origin_form} {version}", f"Host: {netloc}", *kept, "Connection: close"]
        )
        upstream_reader, upstream_writer = upstream
        upstream_writer.write(head.encode("latin-1") + b"\r\n\r\n")
        await upstream_writer.drain()
        await self._relay(reader, writer, upstream_reader, upstream_writer)

    async def _open(
        self, url: str, reported: str, writer: asyncio.StreamWriter
    ) -> StreamPair | None:
        try:
            target = await self._guard.validate(url)
        except UnsafeUrl:
            self.blocked.record(reported)
            await _reply(writer, 403)
            return None
        for address in target.ips:
            try:
                async with asyncio.timeout(CONNECT_TIMEOUT_SECONDS):
                    return await self._connector(str(address), target.port)
            except (OSError, TimeoutError):
                continue
        await _reply(writer, 502)
        return None

    async def _relay(
        self,
        client_reader: asyncio.StreamReader,
        client_writer: asyncio.StreamWriter,
        upstream_reader: asyncio.StreamReader,
        upstream_writer: asyncio.StreamWriter,
    ) -> None:
        downstream = asyncio.create_task(self._pipe(upstream_reader, client_writer, count=True))
        upstream = asyncio.create_task(self._pipe(client_reader, upstream_writer, count=False))
        try:
            await asyncio.wait({downstream, upstream}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            downstream.cancel()
            upstream.cancel()
            await asyncio.gather(downstream, upstream, return_exceptions=True)
            upstream_writer.close()

    async def _pipe(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, *, count: bool
    ) -> None:
        while True:
            async with asyncio.timeout(IDLE_TIMEOUT_SECONDS):
                data = await reader.read(CHUNK_BYTES)
            if not data:
                return
            if count:
                self._downstream_bytes += len(data)
                if self._downstream_bytes > self._max_downstream_bytes:
                    logger.warning("Egress proxy byte budget exhausted; closing connection")
                    return
            writer.write(data)
            await writer.drain()


async def _discard_input(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    # Closing with unread input makes the kernel send RST, which can destroy the error response
    # before the client reads it; half-close and drain briefly instead.
    if writer.can_write_eof():
        writer.write_eof()
    with contextlib.suppress(ConnectionError, TimeoutError):
        async with asyncio.timeout(HEAD_TIMEOUT_SECONDS):
            while await reader.read(CHUNK_BYTES):
                pass


async def _reply(writer: asyncio.StreamWriter, status: int) -> None:
    writer.write(
        f"HTTP/1.1 {status} {REASONS[status]}\r\n"
        "Content-Length: 0\r\nConnection: close\r\n\r\n".encode("latin-1")
    )
    with contextlib.suppress(ConnectionError):
        await writer.drain()
