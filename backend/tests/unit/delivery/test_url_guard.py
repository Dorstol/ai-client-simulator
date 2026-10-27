from __future__ import annotations

import asyncio
import gzip
from ipaddress import IPv4Address, IPv6Address, ip_address

import pytest
from pydantic import ValidationError
from src.core.config import Settings, settings
from src.modules.delivery.exceptions import (
    FetchFailed,
    ResponseTooLarge,
    UnsafeUrl,
    UnsafeUrlReason,
)
from src.modules.delivery.url_guard import (
    MAX_BODY_BYTES,
    StableResolver,
    UrlGuard,
    is_public_ip,
    normalize_host,
)

from tests.unit.delivery.conftest import (
    OTHER_PUBLIC_IP,
    PUBLIC_IP,
    RESOLVER_SECRET,
    RecordingBackend,
    StubResolver,
    http_response,
    redirect,
)

HTML = b"<html><body>Hello</body></html>"


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost",
        "http://localhost.",
        "http://LOCALHOST:8000/",
        "http://app.localhost/",
        "http://printer.local/",
        "http://metadata.google.internal/computeMetadata/v1/",
        "http://router.localdomain/",
        "http://nas.home.arpa/",
        "http://intranet/",
        "http://127.0.0.1",
        "http://127.0.0.1.",
        "http://127.1/",
        "http://127.0.1/",
        "http://2130706433/",
        "http://0x7f000001/",
        "http://0x7f.0x0.0x0.0x1/",
        "http://0177.0.0.1/",
        "http://017700000001/",
        "http://0/",
        "http://0.0.0.0",
        "http://169.254.169.254/latest/meta-data",
        "http://168.63.129.16/machine?comp=goalstate",
        "http://[::ffff:168.63.129.16]/",
        "http://10.0.0.5",
        "http://172.16.0.1/",
        "http://192.168.1.1/",
        "http://100.64.0.1/",
        "http://224.0.0.1/",
        "http://255.255.255.255/",
        "http://240.0.0.1/",
        "http://198.18.0.1/",
        "http://[::1]",
        "http://[::]/",
        "http://[::ffff:127.0.0.1]/",
        "http://[::ffff:7f00:1]/",
        "http://[::ffff:169.254.169.254]/",
        "http://[::127.0.0.1]/",
        "http://[64:ff9b::a00:5]/",
        "http://[2002:7f00:1::1]/",
        "http://[2001:0:4136:e378:8000:63bf:3fff:fdd2]/",
        "http://[fc00::1]/",
        "http://[fd12:3456::1]/",
        "http://[fe80::1]/",
        "http://[fe80::1%25en0]/",
        "http://[fec0::1]/",
        "http://[ff02::1]/",
        "http://[127.0.0.1]/",
        "http://%31%32%37.0.0.1/",
        "http://１２７.０.０.１/",
        "http://example.com\\@127.0.0.1/",
        "http://exa mple.com/",
        "http://example.com\t/",
        "file:///etc/passwd",
        "ftp://x",
        "ftp://site.example/",
        "gopher://site.example/",
        "javascript:alert(1)",
        "data:text/html,hi",
        "//site.example/",
        "site.example",
        "http://",
        "http:///path",
        "http://user:pw@example.com",
        "http://user@site.example/",
        "http://:pw@site.example/",
        "http://site.example:0/",
        "http://site.example:65536/",
        "http://site.example:http/",
        "http://" + "a" * 250 + ".example/",
        "http://" + "a" * 64 + ".example/",
        "http://-bad.example/",
        "http://bad-.example/",
        "http://site..example/",
        "http://1.2.3.4.5/",
        "http://256.0.0.1/",
        "http://08.0.0.1/",
        "http://0x/",
        "http://site.0x10/",
        "http://internal.example/",
        "http://mixed.example/",
        "http://metadata.example/latest/meta-data",
        "http://v6private.example/",
        "http://mapped.example/",
        "http://empty.example/",
        "http://unknown.example/",
        "https://site.example/" + "a" * 2100,
    ],
)
async def test_validate_rejects(guard: UrlGuard, url: str) -> None:
    with pytest.raises(UnsafeUrl):
        await guard.validate(url)


async def test_validate_accepts_public_hostname(guard: UrlGuard) -> None:
    safe = await guard.validate("https://Site.Example./path?q=1#frag")

    assert safe.url == "https://Site.Example./path?q=1#frag"
    assert safe.scheme == "https"
    assert safe.host == "site.example"
    assert safe.port == 443
    assert safe.ips == [IPv4Address(PUBLIC_IP)]


@pytest.mark.parametrize(
    ("url", "host", "port"),
    [
        ("http://93.184.216.34:443/", "93.184.216.34", 443),
        ("http://1572395042/", "93.184.216.34", 80),
        ("http://0x5db8d822/", "93.184.216.34", 80),
        ("http://[2606:4700:4700::1111]/", "2606:4700:4700::1111", 80),
        ("http://[::ffff:93.184.216.34]/", "::ffff:5db8:d822", 80),
        ("http://сайт.example/", "xn--80aswg.example", 80),
    ],
)
async def test_validate_accepts_public_literals_without_dns(url: str, host: str, port: int) -> None:
    resolver = StubResolver.static({"xn--80aswg.example": [PUBLIC_IP]})

    safe = await UrlGuard(resolver=resolver).validate(url)

    assert (safe.host, safe.port) == (host, port)
    assert resolver.calls == ([] if host != "xn--80aswg.example" else [host])


async def test_validate_rejects_when_any_resolved_address_is_private(
    guard: UrlGuard, resolver: StubResolver
) -> None:
    with pytest.raises(UnsafeUrl):
        await guard.validate("https://mixed.example/")

    assert resolver.calls == ["mixed.example"]


async def test_unsafe_url_message_does_not_echo_resolver_details(guard: UrlGuard) -> None:
    with pytest.raises(UnsafeUrl) as caught:
        await guard.validate("http://unknown.example/")

    assert caught.value.code == "UNSAFE_URL"
    assert caught.value.status_code == 422
    assert RESOLVER_SECRET not in caught.value.message
    assert "unknown.example" not in caught.value.message
    assert caught.value.__cause__ is None
    assert caught.value.__suppress_context__


async def test_unsafe_url_message_does_not_echo_private_address(guard: UrlGuard) -> None:
    with pytest.raises(UnsafeUrl) as caught:
        await guard.validate("http://internal.example/")

    assert "10.0.0.5" not in caught.value.message


async def test_unsafe_url_records_reason_for_operators(guard: UrlGuard) -> None:
    with pytest.raises(UnsafeUrl) as caught:
        await guard.validate("http://internal.example/")

    assert caught.value.reason == UnsafeUrlReason.NON_PUBLIC_ADDRESS


async def test_default_guard_is_strict_about_loopback() -> None:
    with pytest.raises(UnsafeUrl):
        await UrlGuard().validate("http://127.0.0.1:8000/")


async def test_injected_policy_and_ports_can_allow_a_local_server_for_tests() -> None:
    def allow_loopback(ip: IPv4Address | IPv6Address) -> bool:
        return ip == IPv4Address("127.0.0.1") or is_public_ip(ip)

    guard = UrlGuard(ip_policy=allow_loopback, allowed_ports=frozenset({8000}))
    safe = await guard.validate("http://127.0.0.1:8000/")

    assert safe.ips == [IPv4Address("127.0.0.1")]
    with pytest.raises(UnsafeUrl):
        await UrlGuard(ip_policy=allow_loopback).validate("http://127.0.0.1:8000/")


@pytest.mark.parametrize("port", [8080, 2375, 22, 25, 5433, 6379, 8443, 1, 65535])
async def test_validate_rejects_ports_other_than_80_and_443(
    guard: UrlGuard, resolver: StubResolver, port: int
) -> None:
    for scheme in ("http", "https"):
        with pytest.raises(UnsafeUrl) as caught:
            await guard.validate(f"{scheme}://site.example:{port}/")
        assert caught.value.reason == UnsafeUrlReason.PORT

    assert resolver.calls == []


@pytest.mark.parametrize(
    ("url", "port"),
    [
        ("http://site.example/", 80),
        ("https://site.example/", 443),
        ("http://site.example:80/", 80),
        ("https://site.example:443/", 443),
        ("http://site.example:443/", 443),
        ("https://site.example:80/", 80),
    ],
)
async def test_validate_accepts_ports_80_and_443_for_either_scheme(
    guard: UrlGuard, url: str, port: int
) -> None:
    assert (await guard.validate(url)).port == port


async def test_checker_deny_ips_rejects_listed_addresses(
    resolver: StubResolver, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "checker_deny_ips", f"{PUBLIC_IP}, 2606:4700::/32")
    guard = UrlGuard(resolver=resolver)

    for url in (
        "https://site.example/",
        "http://[2606:4700:4700::1111]/",
        f"http://[::ffff:{PUBLIC_IP}]/",
        f"http://[64:ff9b::{PUBLIC_IP}]/",
    ):
        with pytest.raises(UnsafeUrl):
            await guard.validate(url)
    assert (await guard.validate("https://other.example/")).ips == [IPv4Address(OTHER_PUBLIC_IP)]


async def test_checker_deny_ips_applies_even_with_a_permissive_injected_policy(
    resolver: StubResolver, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "checker_deny_ips", PUBLIC_IP)

    def allow_everything(ip: IPv4Address | IPv6Address) -> bool:
        return True

    with pytest.raises(UnsafeUrl):
        await UrlGuard(resolver=resolver, ip_policy=allow_everything).validate(
            "https://site.example/"
        )


async def test_checker_deny_ips_is_empty_by_default_and_changes_nothing(
    guard: UrlGuard,
) -> None:
    assert Settings.model_fields["checker_deny_ips"].default == ""
    assert Settings(_env_file=None).checker_deny_networks == []  # pyright: ignore[reportCallIssue]

    assert (await guard.validate("https://site.example/")).ips == [IPv4Address(PUBLIC_IP)]


@pytest.mark.parametrize("value", ["not-an-ip", "10.0.0.0/33", "93.184.216.34,,nope"])
def test_checker_deny_ips_rejects_invalid_entries(value: str) -> None:
    with pytest.raises(ValidationError):
        Settings(checker_deny_ips=value)


async def test_stable_dns_reuses_the_first_answer_for_a_host() -> None:
    resolver = StubResolver({"rebind.example": [[PUBLIC_IP], ["168.63.129.16"], [OTHER_PUBLIC_IP]]})
    guard = UrlGuard(resolver=resolver).with_stable_dns()

    first = await guard.validate("https://rebind.example/a")
    later = await asyncio.gather(*(guard.validate("https://rebind.example/b") for _ in range(5)))

    assert first.ips == [IPv4Address(PUBLIC_IP)]
    assert all(result.ips == [IPv4Address(PUBLIC_IP)] for result in later)
    assert resolver.calls == ["rebind.example"]


async def test_stable_dns_shares_one_lookup_between_concurrent_checks() -> None:
    resolver = StubResolver({"rebind.example": [[PUBLIC_IP], [OTHER_PUBLIC_IP]]})
    guard = UrlGuard(resolver=resolver).with_stable_dns()

    results = await asyncio.gather(*(guard.validate("https://rebind.example/") for _ in range(5)))

    assert {str(result.ips[0]) for result in results} == {PUBLIC_IP}
    assert resolver.calls == ["rebind.example"]


async def test_stable_dns_caps_distinct_hosts_per_check() -> None:
    resolver = StubResolver.static({"a.example": [PUBLIC_IP], "b.example": [PUBLIC_IP]})
    guard = UrlGuard(resolver=StableResolver(resolver, max_hosts=1))

    await guard.validate("https://a.example/")
    with pytest.raises(UnsafeUrl):
        await guard.validate("https://b.example/")


def test_with_stable_dns_is_idempotent(guard: UrlGuard) -> None:
    stable = guard.with_stable_dns()

    assert stable.with_stable_dns() is stable
    assert stable is not guard


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "10.1.2.3",
        "172.31.255.255",
        "192.168.0.1",
        "169.254.169.254",
        "168.63.129.16",
        "::ffff:168.63.129.16",
        "fd00:ec2::254",
        "100.100.100.200",
        "192.0.0.192",
        "100.64.0.1",
        "100.127.255.254",
        "0.0.0.0",
        "224.0.0.251",
        "239.255.255.250",
        "255.255.255.255",
        "192.0.2.1",
        "198.51.100.1",
        "203.0.113.1",
        "::",
        "::1",
        "::ffff:10.0.0.1",
        "::ffff:0.0.0.0",
        "::10.0.0.1",
        "64:ff9b::7f00:1",
        "64:ff9b:1::1",
        "2002:a00:1::",
        "2001::1",
        "2001:db8::1",
        "fc00::1",
        "fdff:ffff::1",
        "fe80::1",
        "fec0::1",
        "ff02::1",
        "ff0e::1",
        "100::1",
    ],
)
def test_is_public_ip_rejects(address: str) -> None:
    assert not is_public_ip(ip_address(address))


@pytest.mark.parametrize(
    "address",
    [
        "93.184.216.34",
        "1.1.1.1",
        "2606:4700:4700::1111",
        "::ffff:93.184.216.34",
        "64:ff9b::5db8:d822",
    ],
)
def test_is_public_ip_accepts(address: str) -> None:
    assert is_public_ip(ip_address(address))


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("2130706433", "127.0.0.1"),
        ("0x7f000001", "127.0.0.1"),
        ("0177.0.0.01", "127.0.0.1"),
        ("127.1", "127.0.0.1"),
        ("10.1.65535", "10.1.255.255"),
        ("0x7f.1", "127.0.0.1"),
        ("Example.COM.", "example.com"),
    ],
)
def test_normalize_host_follows_browser_number_parsing(raw: str, expected: str) -> None:
    assert normalize_host(raw)[0] == expected


async def test_fetch_returns_html_body(resolver: StubResolver) -> None:
    backend = RecordingBackend([http_response(body=HTML)])
    guard = UrlGuard(resolver=resolver, network_backend=backend)

    result = await guard.fetch("https://site.example/page")

    assert result.status == 200
    assert result.final_url == "https://site.example/page"
    assert result.content_type == "text/html; charset=utf-8"
    assert result.body_bytes == HTML
    assert backend.connects == [(PUBLIC_IP, 443)]


async def test_fetch_follows_safe_redirect_and_revalidates_each_hop(
    resolver: StubResolver,
) -> None:
    backend = RecordingBackend(
        [redirect("https://other.example/next"), redirect("/final"), http_response(body=HTML)]
    )
    guard = UrlGuard(resolver=resolver, network_backend=backend)

    result = await guard.fetch("https://site.example/start")

    assert result.final_url == "https://other.example/final"
    assert backend.connects == [(PUBLIC_IP, 443), (OTHER_PUBLIC_IP, 443), (OTHER_PUBLIC_IP, 443)]
    assert resolver.calls == ["site.example", "other.example"]


@pytest.mark.parametrize(
    "location",
    [
        "http://internal.example/secret",
        "http://169.254.169.254/latest/meta-data/",
        "http://127.0.0.1:8080/admin",
        "http://[::1]/",
        "http://localhost/",
        "file:///etc/passwd",
        "http://user:pw@site.example/",
    ],
)
async def test_fetch_rejects_redirect_to_private_ip(resolver: StubResolver, location: str) -> None:
    backend = RecordingBackend([redirect(location), http_response(body=b"secret")])
    guard = UrlGuard(resolver=resolver, network_backend=backend)

    with pytest.raises(UnsafeUrl):
        await guard.fetch("https://site.example/")

    assert backend.connects == [(PUBLIC_IP, 443)]


async def test_fetch_rejects_redirect_to_another_port(resolver: StubResolver) -> None:
    backend = RecordingBackend([redirect("https://site.example:8443/admin"), http_response()])
    guard = UrlGuard(resolver=resolver, network_backend=backend)

    with pytest.raises(UnsafeUrl):
        await guard.fetch("https://site.example/")

    assert backend.connects == [(PUBLIC_IP, 443)]


async def test_fetch_reuses_the_first_vetted_answer_across_redirects() -> None:
    resolver = StubResolver({"rebind.example": [[PUBLIC_IP], ["168.63.129.16"]]})
    backend = RecordingBackend([redirect("/next"), http_response(body=HTML)])
    guard = UrlGuard(resolver=resolver, network_backend=backend)

    result = await guard.fetch("https://rebind.example/start")

    assert result.body_bytes == HTML
    assert backend.connects == [(PUBLIC_IP, 443), (PUBLIC_IP, 443)]
    assert resolver.calls == ["rebind.example"]


async def test_fetch_gives_up_after_three_redirects(resolver: StubResolver) -> None:
    backend = RecordingBackend([redirect(f"/hop{n}") for n in range(5)])
    guard = UrlGuard(resolver=resolver, network_backend=backend)

    with pytest.raises(FetchFailed):
        await guard.fetch("https://site.example/")

    assert len(backend.connects) == 4


async def test_fetch_aborts_over_size_cap(resolver: StubResolver) -> None:
    chunk = b"x" * 65536
    total_chunks = (MAX_BODY_BYTES // len(chunk)) + 32
    backend = RecordingBackend([http_response(chunks=[chunk] * total_chunks)])
    guard = UrlGuard(resolver=resolver, network_backend=backend)

    with pytest.raises(ResponseTooLarge):
        await guard.fetch("https://site.example/huge")

    [stream] = backend.streams
    assert len(stream.chunks) >= 16


async def test_fetch_rejects_declared_oversize_body_without_reading(
    resolver: StubResolver,
) -> None:
    backend = RecordingBackend(
        [http_response(headers={"Content-Length": str(MAX_BODY_BYTES + 1)}, body=b"x")]
    )
    guard = UrlGuard(resolver=resolver, network_backend=backend)

    with pytest.raises(ResponseTooLarge):
        await guard.fetch("https://site.example/huge")


async def test_fetch_accepts_body_exactly_at_cap(resolver: StubResolver) -> None:
    body = b"y" * MAX_BODY_BYTES
    backend = RecordingBackend([http_response(body=body)])
    guard = UrlGuard(resolver=resolver, network_backend=backend)

    result = await guard.fetch("https://site.example/")

    assert len(result.body_bytes) == MAX_BODY_BYTES


async def test_fetch_decompresses_gzip(resolver: StubResolver) -> None:
    backend = RecordingBackend(
        [http_response(headers={"Content-Encoding": "gzip"}, body=gzip.compress(HTML))]
    )
    guard = UrlGuard(resolver=resolver, network_backend=backend)

    assert (await guard.fetch("https://site.example/")).body_bytes == HTML


async def test_fetch_rejects_gzip_bomb(resolver: StubResolver) -> None:
    bomb = gzip.compress(b"\0" * (MAX_BODY_BYTES * 4))
    assert len(bomb) < MAX_BODY_BYTES
    backend = RecordingBackend([http_response(headers={"Content-Encoding": "gzip"}, body=bomb)])
    guard = UrlGuard(resolver=resolver, network_backend=backend)

    with pytest.raises(ResponseTooLarge):
        await guard.fetch("https://site.example/")


async def test_fetch_skips_body_for_non_text_content(resolver: StubResolver) -> None:
    backend = RecordingBackend(
        [http_response(headers={"Content-Type": "image/png"}, body=b"\x89PNG" * 10)]
    )
    guard = UrlGuard(resolver=resolver, network_backend=backend)

    result = await guard.fetch("https://site.example/logo.png")

    assert result.status == 200
    assert result.content_type == "image/png"
    assert result.body_bytes == b""


async def test_fetch_pins_connection_to_vetted_ip_against_dns_rebinding() -> None:
    resolver = StubResolver({"rebind.example": [[PUBLIC_IP], ["10.0.0.5"], ["127.0.0.1"]]})
    backend = RecordingBackend([http_response(body=HTML)])
    guard = UrlGuard(resolver=resolver, network_backend=backend)

    await guard.fetch("https://rebind.example/path")

    assert resolver.calls == ["rebind.example"]
    assert backend.connects == [(PUBLIC_IP, 443)]
    [stream] = backend.streams
    assert stream.tls_server_hostname == "rebind.example"
    assert b"host: rebind.example\r\n" in bytes(stream.written).lower()


async def test_fetch_times_out(resolver: StubResolver) -> None:
    backend = RecordingBackend([http_response(body=HTML)], hang=True)
    guard = UrlGuard(resolver=resolver, network_backend=backend, fetch_timeout_seconds=0.2)

    with pytest.raises(FetchFailed):
        await guard.fetch("https://site.example/")


async def test_fetch_rejects_unsafe_start_url_without_connecting(resolver: StubResolver) -> None:
    backend = RecordingBackend([http_response(body=HTML)])
    guard = UrlGuard(resolver=resolver, network_backend=backend)

    with pytest.raises(UnsafeUrl):
        await guard.fetch("http://169.254.169.254/latest/meta-data")

    assert backend.connects == []


async def test_fetch_maps_protocol_error_to_fetch_failed(resolver: StubResolver) -> None:
    backend = RecordingBackend([[b"garbage that is not http\r\n\r\n"]])
    guard = UrlGuard(resolver=resolver, network_backend=backend)

    with pytest.raises(FetchFailed):
        await guard.fetch("https://site.example/")
