from __future__ import annotations

import asyncio
import re
import socket
import ssl
import zlib
from collections.abc import AsyncIterable, AsyncIterator, Awaitable, Callable, Iterable
from ipaddress import IPv4Address, IPv4Network, IPv6Address, IPv6Network, ip_address, ip_network
from typing import Protocol, cast, runtime_checkable
from urllib.parse import urlsplit

import httpcore
import httpx
from beartype import beartype

from src.core.config import settings
from src.modules.delivery.exceptions import (
    FetchFailed,
    ResponseTooLarge,
    UnsafeUrl,
    UnsafeUrlReason,
)
from src.modules.delivery.schemas import FetchResult, SafeUrl

IPAddress = IPv4Address | IPv6Address
Resolver = Callable[[str, int], Awaitable[list[str]]]
IpPolicy = Callable[[IPAddress], bool]

SCHEME_PORTS = {"http": 80, "https": 443}
# Only the standard web ports: a public address can still be one of our own hosts, and other
# ports there (Docker API, databases, SSH, SMTP) must never be reachable through a delivery URL.
ALLOWED_PORTS = frozenset({80, 443})
MAX_STABLE_HOSTS = 256
MAX_URL_LENGTH = 2048
MAX_HOST_LENGTH = 253
MAX_REDIRECTS = 3
MAX_BODY_BYTES = 2 * 1024 * 1024
FETCH_TIMEOUT_SECONDS = 10.0
RESOLVE_TIMEOUT_SECONDS = 5.0

BLOCKED_NAMES = frozenset({"localhost", "home.arpa"})
BLOCKED_SUFFIXES = (".localhost", ".local", ".internal", ".localdomain", ".home.arpa")
# Browsers strip tabs/newlines and treat "\" as "/" in http(s) URLs; rejecting them outright
# removes any parser differential between this check and the client that later connects.
FORBIDDEN_URL_CHARACTERS = re.compile(r"[\x00-\x20\x7f\\]")
HOST_LABEL = re.compile(r"[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?")
HEX_NUMBER = re.compile(r"0x[0-9a-f]*")
OCTAL_NUMBER = re.compile(r"0[0-7]+")
DECIMAL_NUMBER = re.compile(r"0|[1-9][0-9]*")
ANY_DIGITS = re.compile(r"[0-9]+")

# Python's is_global tracks the IANA registries but varies across patch releases and treats
# multicast, IPv4-compatible and NAT64 addresses as global; this list pins the decision.
NON_PUBLIC_NETWORKS = tuple(
    ip_network(network)
    for network in (
        "0.0.0.0/8",
        "10.0.0.0/8",
        "100.64.0.0/10",
        "127.0.0.0/8",
        "169.254.0.0/16",
        # Azure WireServer: publicly routable, but answers instance metadata and secrets to VMs.
        "168.63.129.16/32",
        "172.16.0.0/12",
        "192.0.0.0/24",
        "192.0.2.0/24",
        "192.88.99.0/24",
        "192.168.0.0/16",
        "198.18.0.0/15",
        "198.51.100.0/24",
        "203.0.113.0/24",
        "224.0.0.0/4",
        "240.0.0.0/4",
        "::/96",
        "64:ff9b:1::/48",
        "100::/64",
        "2001::/32",
        "2001:db8::/32",
        "fc00::/7",
        "fe80::/10",
        "fec0::/10",
        "ff00::/8",
    )
)
NAT64_WELL_KNOWN = ip_network("64:ff9b::/96")

TEXT_MEDIA_TYPES = frozenset(
    {"application/json", "application/xml", "application/xhtml+xml", "application/javascript"}
)
REQUEST_HEADERS = {
    "User-Agent": "FreelanceSimulator-Checker/1.0",
    "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.5",
    "Accept-Encoding": "gzip, deflate",
}
GZIP_WBITS = 16 + zlib.MAX_WBITS
TRANSPORT_ERRORS: tuple[type[Exception], ...] = (
    httpx.HTTPError,
    httpx.InvalidURL,
    httpx.StreamError,
    httpcore.TimeoutException,
    httpcore.NetworkError,
    httpcore.ProtocolError,
    httpcore.UnsupportedProtocol,
    OSError,
)


def _embedded_ipv4(ip: IPv6Address) -> IPv4Address | None:
    if ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    if ip in NAT64_WELL_KNOWN:
        return IPv4Address(int(ip) & 0xFFFFFFFF)
    return None


@beartype
def is_public_ip(ip: IPAddress) -> bool:
    if isinstance(ip, IPv6Address):
        if ip.scope_id is not None:
            return False
        embedded = _embedded_ipv4(ip)
        if embedded is not None:
            return is_public_ip(embedded)
        if ip.teredo is not None:
            return False
        if ip.sixtofour is not None and not is_public_ip(ip.sixtofour):
            return False
    if any(ip in network for network in NON_PUBLIC_NETWORKS):
        return False
    return ip.is_global and not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def _parse_ipv4_number(part: str) -> int:
    if HEX_NUMBER.fullmatch(part):
        return int(part[2:] or "0", 16)
    if OCTAL_NUMBER.fullmatch(part):
        return int(part, 8)
    if DECIMAL_NUMBER.fullmatch(part):
        return int(part)
    raise UnsafeUrl(UnsafeUrlReason.HOST)


def _parse_ipv4(host: str) -> IPv4Address:
    """WHATWG host parsing: "127.1", "2130706433", "0x7f.1" and "0177.0.0.1" all mean 127.0.0.1."""
    parts = host.split(".")
    if len(parts) > 4:
        raise UnsafeUrl(UnsafeUrlReason.HOST)
    numbers = [_parse_ipv4_number(part) for part in parts]
    if any(number > 255 for number in numbers[:-1]) or numbers[-1] >= 256 ** (5 - len(numbers)):
        raise UnsafeUrl(UnsafeUrlReason.HOST)
    value = numbers[-1]
    for index, number in enumerate(numbers[:-1]):
        value += number << (8 * (3 - index))
    return IPv4Address(value)


@beartype
def normalize_host(raw: str) -> tuple[str, IPAddress | None]:
    """Return the host as a browser would connect to it, plus the address for IP literals."""
    host = raw[1:-1] if raw.startswith("[") and raw.endswith("]") else raw
    if ":" in host:
        try:
            address = IPv6Address(host)
        except ValueError:
            raise UnsafeUrl(UnsafeUrlReason.HOST) from None
        return str(address), address
    if not host.isascii():
        try:
            host = host.encode("idna").decode("ascii")
        except UnicodeError:
            raise UnsafeUrl(UnsafeUrlReason.HOST) from None
    host = host.lower().removesuffix(".")
    if not host or len(host) > MAX_HOST_LENGTH:
        raise UnsafeUrl(UnsafeUrlReason.HOST)
    last_label = host.rsplit(".", 1)[-1]
    if ANY_DIGITS.fullmatch(last_label) or HEX_NUMBER.fullmatch(last_label):
        ipv4 = _parse_ipv4(host)
        return str(ipv4), ipv4
    labels = host.split(".")
    if not all(HOST_LABEL.fullmatch(label) for label in labels):
        raise UnsafeUrl(UnsafeUrlReason.HOST)
    if len(labels) < 2 or host in BLOCKED_NAMES or host.endswith(BLOCKED_SUFFIXES):
        raise UnsafeUrl(UnsafeUrlReason.BLOCKED_NAME)
    return host, None


@beartype
def parse_url(url: str) -> tuple[str, str, int, IPAddress | None]:
    """Split and normalize a URL: (scheme, host, port, address when the host is an IP literal)."""
    if len(url) > MAX_URL_LENGTH or FORBIDDEN_URL_CHARACTERS.search(url):
        raise UnsafeUrl(UnsafeUrlReason.MALFORMED)
    try:
        parts = urlsplit(url)
        port = parts.port
        hostname = parts.hostname
    except ValueError:
        raise UnsafeUrl(UnsafeUrlReason.MALFORMED) from None
    scheme = parts.scheme.lower()
    if scheme not in SCHEME_PORTS:
        raise UnsafeUrl(UnsafeUrlReason.SCHEME)
    if "@" in parts.netloc:
        raise UnsafeUrl(UnsafeUrlReason.CREDENTIALS)
    if not hostname or parts.netloc.startswith("[") != (":" in hostname):
        raise UnsafeUrl(UnsafeUrlReason.HOST)
    port = SCHEME_PORTS[scheme] if port is None else port
    if not 1 <= port <= 65535:
        raise UnsafeUrl(UnsafeUrlReason.PORT)
    host, address = normalize_host(hostname)
    return scheme, host, port, address


def _default_network_backend() -> httpcore.AsyncNetworkBackend:
    backend = httpcore.AnyIOBackend()
    if not isinstance(backend, httpcore.AsyncNetworkBackend):
        raise RuntimeError("httpcore was installed without its anyio backend")
    return backend


@beartype
async def system_resolver(host: str, port: int) -> list[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(
        host, port, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP
    )
    return [str(info[4][0]) for info in infos]


def _is_text_like(content_type: str) -> bool:
    media_type = content_type.split(";", 1)[0].strip().lower()
    return (
        media_type.startswith("text/")
        or media_type in TEXT_MEDIA_TYPES
        or media_type.endswith(("+json", "+xml"))
    )


def _decode(raw: bytes, content_encoding: str) -> bytes:
    encoding = content_encoding.strip().lower()
    if encoding in ("", "identity"):
        return raw
    if encoding in ("gzip", "x-gzip"):
        wbits = GZIP_WBITS
    elif encoding == "deflate":
        wbits = zlib.MAX_WBITS
    else:
        raise FetchFailed()
    try:
        body = zlib.decompressobj(wbits).decompress(raw, MAX_BODY_BYTES + 1)
    except zlib.error:
        raise FetchFailed() from None
    if len(body) > MAX_BODY_BYTES:
        raise ResponseTooLarge()
    return body


async def _read_body(response: httpx.Response) -> bytes:
    if not _is_text_like(response.headers.get("content-type", "")):
        return b""
    declared = response.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_BODY_BYTES:
        raise ResponseTooLarge()
    raw = bytearray()
    async for chunk in response.aiter_raw():
        raw += chunk
        if len(raw) > MAX_BODY_BYTES:
            raise ResponseTooLarge()
    return _decode(bytes(raw), response.headers.get("content-encoding", ""))


# Not @beartype: httpcore's SOCKET_OPTION hint uses typing.Tuple, which beartype deprecates.
class PinnedBackend(httpcore.AsyncNetworkBackend):
    """Connects only to the addresses the guard vetted for this hop, never re-resolving the name.

    TLS still uses the original hostname for SNI and certificate checks because httpcore passes
    the request host to start_tls; only the TCP destination is pinned.
    """

    def __init__(self, inner: httpcore.AsyncNetworkBackend, target: SafeUrl) -> None:
        self._inner = inner
        self._target = target

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        try:
            normalized, _ = normalize_host(host)
        except UnsafeUrl:
            raise httpcore.ConnectError("Connection target was not validated") from None
        if normalized != self._target.host or port != self._target.port:
            raise httpcore.ConnectError("Connection target was not validated")
        last_error: Exception | None = None
        for address in self._target.ips:
            try:
                return await self._inner.connect_tcp(
                    str(address),
                    port,
                    timeout=timeout,
                    local_address=local_address,
                    socket_options=socket_options,
                )
            except (httpcore.ConnectError, httpcore.ConnectTimeout, OSError) as error:
                last_error = error
        raise httpcore.ConnectError("Could not connect to any vetted address") from last_error

    async def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        raise httpcore.ConnectError("Unix sockets are not allowed")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


@runtime_checkable
class _SupportsAclose(Protocol):
    async def aclose(self) -> None: ...


class _CoreResponseStream(httpx.AsyncByteStream):
    def __init__(self, stream: AsyncIterable[bytes]) -> None:
        self._stream = stream

    async def __aiter__(self) -> AsyncIterator[bytes]:
        async for part in self._stream:
            yield part

    async def aclose(self) -> None:
        if isinstance(self._stream, _SupportsAclose):
            await self._stream.aclose()


@beartype
class PinnedTransport(httpx.AsyncBaseTransport):
    def __init__(self, backend: httpcore.AsyncNetworkBackend, ssl_context: ssl.SSLContext) -> None:
        self._pool = httpcore.AsyncConnectionPool(
            ssl_context=ssl_context, network_backend=backend, max_connections=1, retries=0
        )

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if not isinstance(request.stream, httpx.AsyncByteStream):
            raise TypeError("PinnedTransport needs an async request stream")
        core_response = await self._pool.handle_async_request(
            httpcore.Request(
                method=request.method,
                url=httpcore.URL(
                    scheme=request.url.raw_scheme,
                    host=request.url.raw_host,
                    port=request.url.port,
                    target=request.url.raw_path,
                ),
                headers=request.headers.raw,
                content=request.stream,
                extensions=cast("dict[str, object]", request.extensions),
            )
        )
        if not isinstance(core_response.stream, AsyncIterable):
            raise TypeError("httpcore returned a sync stream to an async transport")
        return httpx.Response(
            status_code=core_response.status,
            headers=core_response.headers,
            stream=_CoreResponseStream(core_response.stream),
        )

    async def aclose(self) -> None:
        await self._pool.aclose()


def _consume_failure(answer: asyncio.Future[list[str]]) -> None:
    if not answer.cancelled():
        answer.exception()


@beartype
class StableResolver:
    """Resolves each hostname once and replays that answer for the rest of one check.

    A rebinding DNS server can otherwise hand out a vetted public address for the first
    connection and a different one (another public host of ours, a metadata endpoint) for the
    next. Failed lookups are not cached because they never produced an address to connect to.
    """

    def __init__(self, inner: Resolver, *, max_hosts: int = MAX_STABLE_HOSTS) -> None:
        self._inner = inner
        self._max_hosts = max_hosts
        self._answers: dict[str, asyncio.Future[list[str]]] = {}

    async def __call__(self, host: str, port: int) -> list[str]:
        answer = self._answers.get(host)
        if answer is None:
            if len(self._answers) >= self._max_hosts:
                raise OSError("Too many distinct hosts in one check")
            answer = asyncio.ensure_future(self._inner(host, port))
            answer.add_done_callback(_consume_failure)
            self._answers[host] = answer
        try:
            # Shielded: one caller's timeout must not cancel the lookup the others share.
            return list(await asyncio.shield(answer))
        except Exception:
            if answer.done() and self._answers.get(host) is answer:
                del self._answers[host]
            raise


@beartype
class UrlGuard:
    """SSRF gate for user-supplied URLs.

    Production code uses the default constructor: public addresses on ports 80 and 443 only.
    Settings can only add denied addresses (CHECKER_DENY_IPS); tests inject another resolver,
    policy, ports or network through the constructor.
    """

    def __init__(
        self,
        *,
        resolver: Resolver = system_resolver,
        ip_policy: IpPolicy = is_public_ip,
        network_backend: httpcore.AsyncNetworkBackend | None = None,
        fetch_timeout_seconds: float = FETCH_TIMEOUT_SECONDS,
        allowed_ports: frozenset[int] = ALLOWED_PORTS,
    ) -> None:
        self._resolver = resolver
        self._ip_policy = ip_policy
        self._network_backend = network_backend or _default_network_backend()
        self._fetch_timeout_seconds = fetch_timeout_seconds
        self._allowed_ports = allowed_ports
        self._deny_networks: tuple[IPv4Network | IPv6Network, ...] = tuple(
            settings.checker_deny_networks
        )
        self._ssl_context: ssl.SSLContext | None = None

    def with_stable_dns(self) -> UrlGuard:
        """A guard for one check: each hostname is resolved once and its vetted answer reused."""
        if isinstance(self._resolver, StableResolver):
            return self
        return UrlGuard(
            resolver=StableResolver(self._resolver),
            ip_policy=self._ip_policy,
            network_backend=self._network_backend,
            fetch_timeout_seconds=self._fetch_timeout_seconds,
            allowed_ports=self._allowed_ports,
        )

    async def validate(self, url: str) -> SafeUrl:
        scheme, host, port, literal = parse_url(url)
        if port not in self._allowed_ports:
            raise UnsafeUrl(UnsafeUrlReason.PORT)
        ips = [literal] if literal is not None else await self._resolve(host, port)
        if not ips:
            raise UnsafeUrl(UnsafeUrlReason.RESOLUTION_FAILED)
        if not all(self._ip_policy(ip) and not self._is_denied(ip) for ip in ips):
            raise UnsafeUrl(UnsafeUrlReason.NON_PUBLIC_ADDRESS)
        return SafeUrl(url=url, scheme=scheme, host=host, port=port, ips=ips)

    async def fetch(self, url: str) -> FetchResult:
        """GET a URL, re-validating every redirect hop; raises ResponseTooLarge over 2 MB."""
        guard = self.with_stable_dns()
        try:
            async with asyncio.timeout(self._fetch_timeout_seconds):
                return await guard._follow(url)
        except TimeoutError:
            raise FetchFailed() from None

    def _is_denied(self, ip: IPAddress) -> bool:
        candidates: list[IPAddress] = [ip]
        if isinstance(ip, IPv6Address) and (embedded := _embedded_ipv4(ip)) is not None:
            candidates.append(embedded)
        return any(
            candidate in network for candidate in candidates for network in self._deny_networks
        )

    async def _resolve(self, host: str, port: int) -> list[IPAddress]:
        try:
            async with asyncio.timeout(RESOLVE_TIMEOUT_SECONDS):
                answers = await self._resolver(host, port)
            return list(dict.fromkeys(ip_address(answer) for answer in answers))
        except (OSError, TimeoutError, ValueError, UnicodeError):
            raise UnsafeUrl(UnsafeUrlReason.RESOLUTION_FAILED) from None

    async def _follow(self, url: str) -> FetchResult:
        current = url
        for _ in range(MAX_REDIRECTS + 1):
            target = await self.validate(current)
            async with self._client(target) as client:
                try:
                    async with client.stream("GET", current, headers=REQUEST_HEADERS) as response:
                        location = response.headers.get("location")
                        if response.is_redirect and location:
                            current = str(response.url.join(location))
                            continue
                        body = await _read_body(response)
                        return FetchResult(
                            status=response.status_code,
                            final_url=current,
                            content_type=response.headers.get("content-type", "")[:200],
                            body_bytes=body,
                        )
                except TRANSPORT_ERRORS:
                    raise FetchFailed() from None
        raise FetchFailed()

    def _client(self, target: SafeUrl) -> httpx.AsyncClient:
        if self._ssl_context is None:
            self._ssl_context = httpx.create_ssl_context(trust_env=False)
        transport = PinnedTransport(PinnedBackend(self._network_backend, target), self._ssl_context)
        return httpx.AsyncClient(
            transport=transport,
            follow_redirects=False,
            trust_env=False,
            timeout=self._fetch_timeout_seconds,
        )
