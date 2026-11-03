from __future__ import annotations

import socket
import threading
import time
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import IPv4Address, IPv6Address

import pytest
from src.modules.delivery import checker_runner
from src.modules.delivery.checker_runner import CheckerRunner
from src.modules.delivery.egress_proxy import (
    MAX_BLOCKED_HOSTS,
    MAX_HOST_CHARS,
    BlockedHook,
    BlockedRequests,
)
from src.modules.delivery.url_guard import UrlGuard, is_public_ip
from src.modules.library.schemas import ChecklistItem, ChecklistKind

from tests.unit.delivery.conftest import (
    CHROMIUM_SANDBOX_FOR_TESTS,
    RSS_GROWTH_LIMIT_BYTES,
    StubResolver,
    peak_rss_bytes,
)

# Distinct hosts, well above the five the record keeps.
FLOOD_REQUESTS = 40

HOME = """<!doctype html>
<html><head>
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Sunrise Bakery</title>
</head><body>
<h1>Welcome to Sunrise Bakery</h1>
<section id="booking">Book a table</section>
<form id="contact" method="post" action="/contact">
  <input name="name"><input name="email"><button type="submit">Send</button>
</form>
<button type="button" id="hours-toggle">Opening hours</button>
<p id="hours" hidden>Open daily from 7 am</p>
<script>
  document.getElementById("hours-toggle").addEventListener("click", () => {
    document.getElementById("hours").hidden = false;
  });
</script>
</body></html>"""

HOSTILE = """<!doctype html>
<html><body>
<h1>Hostile page</h1>
<img src="http://169.254.169.254/latest/meta-data/iam.png">
<img src="http://168.63.129.16/machine.png">
<img src="http://10.0.0.5/pixel.png">
<img src="http://[::1]:{v6}/leak-literal.png">
<img src="/bounce">
<img src="http://rebind.test:{v4}/rebind.png">
<script>
  try {{ new WebSocket("ws://127.0.0.1:{v4}/socket"); }} catch (error) {{}}
  document.body.append("sockets: " + typeof WebSocket + " " + typeof Worker);
  fetch("http://metadata.internal/computeMetadata/v1/").catch(() => {{}});
</script>
</body></html>"""

BOUNCE_ONLY = """<!doctype html><html><body><h1>Bounce</h1><img src="/bounce"></body></html>"""

# Synchronous requests finish one by one before the load event, so every one of them reaches
# the proxy (and is refused) before the probe navigation returns.
FLOOD = """<!doctype html><html><body><h1>Flood</h1><script>
  const padding = "p".repeat(16 * 1024);
  for (let i = 0; i < {count}; i++) {{
    const request = new XMLHttpRequest();
    const target = "http://10." + (i >> 8) + "." + (i & 255) + ".1/" + padding + "?" + i;
    request.open("GET", target, false);
    try {{ request.send(); }} catch (error) {{}}
  }}
</script></body></html>"""

# Only the request URL is needed to refuse these, yet Playwright request routing would have
# copied each 30 MB body into the worker.
BODY_FLOOD = """<!doctype html><html><body><h1>Uploads</h1><script>
  const body = "b".repeat(30000000);
  fetch("http://10.0.0.5/upload", {{ method: "POST", body }}).catch(() => {{}});
  const request = new XMLHttpRequest();
  request.open("PUT", "http://169.254.169.254/latest/api/token");
  request.send(body);
</script></body></html>"""


class FixtureSite:
    """Static site on 127.0.0.1 plus a twin on [::1] that stands in for an internal service."""

    def __init__(self) -> None:
        self.hits: list[str] = []
        self.v6_hits: list[str] = []
        self.v4_port = 0
        self.v6_port = 0
        self._servers: list[ThreadingHTTPServer] = []

    def page(self, path: str) -> tuple[int, dict[str, str], str]:
        if path == "/":
            return 200, {}, HOME
        if path == "/hostile":
            return 200, {}, HOSTILE.format(v4=self.v4_port, v6=self.v6_port)
        if path == "/bounce-page":
            return 200, {}, BOUNCE_ONLY
        if path == "/flood":
            return 200, {}, FLOOD.format(count=FLOOD_REQUESTS)
        if path == "/body-flood":
            return 200, {}, BODY_FLOOD.format()
        if path == "/bounce":
            return 302, {"Location": f"http://[::1]:{self.v6_port}/leak-redirect.png"}, ""
        if path == "/redirect-out":
            return 302, {"Location": f"http://[::1]:{self.v6_port}/leak-main"}, ""
        if path == "/broken":
            return 500, {}, "<h1>Internal error</h1>"
        return 200, {"Content-Type": "image/png"}, "png"

    def handler(self, hits: list[str]) -> type[BaseHTTPRequestHandler]:
        site = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                hits.append(self.path)
                status, headers, body = site.page(self.path)
                self._send(status, headers, body)

            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length", "0"))
                hits.append(f"POST {self.path} {self.rfile.read(length).decode()}")
                self._send(200, {}, "<h1>Thanks for your message</h1>")

            def _send(self, status: int, headers: dict[str, str], body: str) -> None:
                payload = body.encode()
                self.send_response(status)
                self.send_header("Content-Type", headers.pop("Content-Type", "text/html"))
                for name, value in headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, format: str, *args: object) -> None:
                pass

        return Handler

    def start(self) -> None:
        v4 = ThreadingHTTPServer(("127.0.0.1", 0), self.handler(self.hits))
        self._serve(v4)
        self.v4_port = v4.server_port

        class V6Server(ThreadingHTTPServer):
            address_family = socket.AF_INET6

        try:
            v6 = V6Server(("::1", 0), self.handler(self.v6_hits))
        except OSError:
            return
        self._serve(v6)
        self.v6_port = v6.server_port

    def _serve(self, server: ThreadingHTTPServer) -> None:
        self._servers.append(server)
        threading.Thread(target=server.serve_forever, daemon=True).start()

    def stop(self) -> None:
        for server in self._servers:
            server.shutdown()
            server.server_close()

    def url(self, path: str = "/") -> str:
        return f"http://site.test:{self.v4_port}{path}"


def allow_ipv4_loopback(ip: IPv4Address | IPv6Address) -> bool:
    return ip == IPv4Address("127.0.0.1") or is_public_ip(ip)


def allow_any_loopback(ip: IPv4Address | IPv6Address) -> bool:
    return ip.is_loopback or is_public_ip(ip)


@pytest.fixture
def site() -> Iterator[FixtureSite]:
    fixture = FixtureSite()
    fixture.start()
    yield fixture
    fixture.stop()


@pytest.fixture
def ipv6_site(site: FixtureSite) -> FixtureSite:
    if not site.v6_port:
        pytest.skip("IPv6 loopback is not available")
    return site


def site_resolver(*, rebind: bool = True) -> StubResolver:
    return StubResolver(
        {
            "site.test": [["127.0.0.1"]],
            "rebind.test": [["127.0.0.1"], ["10.0.0.5"]] if rebind else [["127.0.0.1"]],
        }
    )


def make_checker(
    site: FixtureSite,
    *,
    policy: Callable[[IPv4Address | IPv6Address], bool] = allow_ipv4_loopback,
    resolver: StubResolver | None = None,
    blocked_hosts: list[str] | None = None,
    budget_seconds: float = 60.0,
    step_seconds: float = 10.0,
) -> CheckerRunner:
    guard = UrlGuard(
        resolver=resolver or site_resolver(),
        ip_policy=policy,
        allowed_ports=frozenset({80, 443, site.v4_port, site.v6_port}),
    )
    return CheckerRunner(
        guard,
        lighthouse=False,
        chromium_sandbox=CHROMIUM_SANDBOX_FOR_TESTS,
        on_blocked=None if blocked_hosts is None else blocked_hosts.append,
        budget_seconds=budget_seconds,
        step_seconds=step_seconds,
    )


def auto(item_id: str, scenario: str, **args: str) -> ChecklistItem:
    return ChecklistItem(
        id=item_id, description=item_id, kind=ChecklistKind.AUTO, scenario=scenario, args=args
    )


CHECKLIST = [
    auto("loads", "page_loads"),
    auto("viewport", "has_viewport_meta"),
    auto("brand", "page_has_text", text="sunrise bakery"),
    auto("pricing", "page_has_text", text="pricing table"),
    auto("booking", "element_exists", selector="#booking"),
    auto("gallery", "element_exists", selector="#gallery"),
    auto(
        "contact",
        "form_submits",
        form_selector="#contact",
        values="name=Ada;email=ada@example.com",
        success_text="thanks for your message",
    ),
    auto("phone", "no_horizontal_scroll"),
    auto("hours", "click_changes_text", selector="#hours-toggle", text="open daily from 7"),
    auto("mystery", "teleport_check"),
    ChecklistItem(id="tone", description="Friendly tone", kind=ChecklistKind.AI),
]


async def test_auto_checker_reports_pass_and_fail_per_item(site: FixtureSite) -> None:
    report = await make_checker(site).run(site.url("/"), CHECKLIST)

    assert report.reachable
    assert [(item.id, item.passed) for item in report.items] == [
        ("loads", True),
        ("viewport", True),
        ("brand", True),
        ("pricing", False),
        ("booking", True),
        ("gallery", False),
        ("contact", True),
        ("phone", True),
        ("hours", True),
        ("mystery", False),
    ]
    assert report.items[-1].evidence == "unknown scenario"
    assert report.lighthouse is None
    assert "POST /contact name=Ada&email=ada%40example.com" in site.hits


async def test_requests_to_private_targets_are_aborted(ipv6_site: FixtureSite) -> None:
    blocked_hosts: list[str] = []
    resolver = site_resolver()

    report = await make_checker(ipv6_site, resolver=resolver, blocked_hosts=blocked_hosts).run(
        ipv6_site.url("/hostile"),
        [
            auto("hostile", "page_has_text", text="hostile page"),
            auto("sockets", "page_has_text", text="sockets: undefined undefined"),
        ],
    )

    assert report.reachable
    assert [item.passed for item in report.items] == [True, True]
    assert "/bounce" in ipv6_site.hits
    # Pages have neither WebSocket nor Worker; the proxy also refuses plaintext tunnels.
    assert "/socket" not in ipv6_site.hits
    assert not {"/leak-literal.png", "/leak-redirect.png"} & set(ipv6_site.v6_hits)
    assert {
        "169.254.169.254",
        "168.63.129.16",
        "10.0.0.5",
        "::1",
        "metadata.internal",
    } <= set(blocked_hosts)
    # rebind.test answers 127.0.0.1 first and 10.0.0.5 afterwards: one lookup per run, so the
    # image is served by the first vetted address and the later answer is never used.
    assert "/rebind.png" in ipv6_site.hits
    assert resolver.calls.count("rebind.test") == 1
    assert "rebind.test" not in blocked_hosts


async def test_the_same_page_reaches_loopback_when_the_policy_allows_it(
    ipv6_site: FixtureSite,
) -> None:
    # Control for the test above: the fixture is reachable, so only the guard stops the leaks.
    await make_checker(
        ipv6_site, policy=allow_any_loopback, resolver=site_resolver(rebind=False)
    ).run(ipv6_site.url("/hostile"), [auto("hostile", "page_has_text", text="hostile page")])

    assert {"/leak-literal.png", "/leak-redirect.png"} <= set(ipv6_site.v6_hits)
    assert "/socket" not in ipv6_site.hits


async def test_subresource_redirect_to_private_target_is_blocked_by_the_proxy(
    ipv6_site: FixtureSite,
) -> None:
    blocked_hosts: list[str] = []

    report = await make_checker(ipv6_site, blocked_hosts=blocked_hosts).run(
        ipv6_site.url("/bounce-page"), [auto("bounce", "page_has_text", text="bounce")]
    )

    assert report.items[0].passed
    assert "/bounce" in ipv6_site.hits
    assert "/leak-redirect.png" not in ipv6_site.v6_hits
    # Page routes never see redirect hops, so this record can only come from the proxy.
    assert "::1" in blocked_hosts


async def test_main_document_redirect_to_private_target_is_unreachable(
    ipv6_site: FixtureSite,
) -> None:
    blocked_hosts: list[str] = []

    report = await make_checker(ipv6_site, blocked_hosts=blocked_hosts).run(
        ipv6_site.url("/redirect-out"), [auto("loads", "page_loads")]
    )

    assert not report.reachable
    assert [(item.id, item.passed) for item in report.items] == [("loads", False)]
    assert "/leak-main" not in ipv6_site.v6_hits
    assert "::1" in blocked_hosts


async def test_flood_of_blocked_requests_keeps_bounded_state(
    site: FixtureSite, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorders: list[BlockedRequests] = []

    class SpyBlockedRequests(BlockedRequests):
        def __init__(self, on_blocked: BlockedHook | None = None) -> None:
            super().__init__(on_blocked)
            recorders.append(self)

    monkeypatch.setattr(checker_runner, "BlockedRequests", SpyBlockedRequests)
    started = time.monotonic()

    report = await make_checker(site).run(site.url("/flood"), [])

    assert report.reachable
    assert time.monotonic() - started < 30
    [recorder] = recorders
    assert recorder.count >= FLOOD_REQUESTS
    assert len(recorder.hosts) == MAX_BLOCKED_HOSTS
    assert all(len(host) <= MAX_HOST_CHARS for host in recorder.hosts)
    assert vars(recorder).keys() == {"count", "hosts", "_on_blocked"}


async def test_large_request_bodies_to_blocked_targets_stay_in_the_browser(
    site: FixtureSite,
) -> None:
    blocked_hosts: list[str] = []
    checker = make_checker(site, blocked_hosts=blocked_hosts)
    await checker.run(site.url("/"), [])
    before = peak_rss_bytes()

    report = await checker.run(
        site.url("/body-flood"), [auto("uploads", "page_has_text", text="uploads")]
    )

    assert peak_rss_bytes() - before < RSS_GROWTH_LIMIT_BYTES
    assert report.items[0].passed
    assert {"10.0.0.5", "169.254.169.254"} <= set(blocked_hosts)


async def test_unsafe_url_is_never_opened() -> None:
    report = await CheckerRunner(UrlGuard(), lighthouse=False).run(
        "http://169.254.169.254/latest/meta-data/", [auto("loads", "page_loads")]
    )

    assert not report.reachable
    assert report.items[0].id == "loads"
    assert not report.items[0].passed
    assert report.lighthouse is None


async def test_error_status_makes_site_unreachable(site: FixtureSite) -> None:
    report = await make_checker(site).run(
        site.url("/broken"), [auto("loads", "page_loads"), auto("brand", "page_has_text", text="x")]
    )

    assert not report.reachable
    assert [(item.passed, item.evidence) for item in report.items] == [
        (False, "site unreachable"),
        (False, "site unreachable"),
    ]


async def test_overall_budget_fails_the_remaining_items(site: FixtureSite) -> None:
    never = auto(
        "never", "form_submits", form_selector="#contact", values="", success_text="no such text"
    )
    checker = make_checker(site, budget_seconds=4.0, step_seconds=30.0)
    started = time.monotonic()

    report = await checker.run(site.url("/"), [never, auto("brand", "page_has_text", text="x")])

    assert time.monotonic() - started < 15
    assert [(item.id, item.passed) for item in report.items] == [
        ("never", False),
        ("brand", False),
    ]
    assert all(item.evidence == "time budget exceeded" for item in report.items)
