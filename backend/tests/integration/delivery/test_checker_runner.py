"""Gate tests: a hostile page cannot make the worker process grow, and no process survives."""

from __future__ import annotations

import asyncio
import os
import threading
import time
from collections.abc import AsyncIterator, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import IPv4Address, IPv6Address

import pytest
from src.modules.delivery.checker_runner import RESOURCE_LIMITS, CheckerRunner, process_table
from src.modules.delivery.url_guard import UrlGuard, is_public_ip
from src.modules.library.schemas import ChecklistItem, ChecklistKind

from tests.unit.delivery.conftest import (
    CHROMIUM_SANDBOX_FOR_TESTS,
    RSS_GROWTH_LIMIT_BYTES,
    StubResolver,
    peak_rss_bytes,
)

GATE_TIMEOUT_SECONDS = 45.0
BIG = "'x'.repeat(30000000)"
PAGES = {
    "/": "<h1>Gate page</h1>",
    "/uncaught-error": f"<h1>Gate page</h1><script>setTimeout(() => {{ throw new Error({BIG}); }});"
    "</script>",
    "/worker-error": "<h1>Gate page</h1><script>document.body.append(' workers: ' + typeof Worker);"
    "try { new Worker(URL.createObjectURL(new Blob([\"throw 'w'.repeat(30000000);\"]))); }"
    " catch (error) {}</script>",
    "/overlay": '<h1>Gate page</h1><form id="contact"><input name="q"><button type="submit">Send'
    "</button></form><script>const shield = document.createElement('x-' + 'a'.repeat(30000000));"
    "shield.style.cssText = 'position:fixed;inset:0;z-index:9;display:block;background:#fff';"
    "document.body.append(shield);</script>",
    "/post-navigation": '<h1>Gate page</h1><form id="upload" method="post" action="/sink">'
    '<textarea name="t"></textarea></form><script>const form = document.getElementById("upload");'
    f"form.t.value = {BIG}; form.submit();</script>",
    "/iframe-name": "<h1>Gate page</h1><script>const frame = document.createElement('iframe');"
    f"frame.name = {BIG}; document.body.append(frame);</script>",
}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        self._send(PAGES.get(self.path, "<p>missing</p>"))

    def do_POST(self) -> None:  # noqa: N802
        remaining = int(self.headers.get("Content-Length", "0"))
        while remaining > 0:
            chunk = self.rfile.read(min(remaining, 1 << 20))
            if not chunk:
                break
            remaining -= len(chunk)
        self._send("<h1>Received</h1>")

    def _send(self, body: str) -> None:
        payload = f"<!doctype html><html><body>{body}</body></html>".encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, format: str, *args: object) -> None:
        pass


class ProcessWatch:
    """Records the check's process tree while it runs: the child, everything that descends from
    it and every process sharing a group with them (Chromium runs in a group of its own)."""

    def __init__(self) -> None:
        self.group = 0
        self.pids: set[int] = set()
        self._task: asyncio.Task[None] | None = None

    def started(self, pid: int) -> None:
        self.group = pid
        self.pids.add(pid)
        self._task = asyncio.create_task(self._poll())

    async def _poll(self) -> None:
        groups = {self.group}
        while True:
            table = await process_table()
            grown = True
            while grown:
                before = len(self.pids)
                for row in table:
                    if row.ppid in self.pids or row.pgid in groups:
                        self.pids.add(row.pid)
                        groups.add(row.pgid)
                grown = len(self.pids) > before
            await asyncio.sleep(0.1)

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

    async def survivors(self, within: float = 5.0) -> set[int]:
        deadline = time.monotonic() + within
        alive = set(self.pids)
        while alive and time.monotonic() < deadline:
            alive = {pid for pid in alive if _exists(pid)}
            await asyncio.sleep(0.1)
        return alive


def _exists(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def auto(item_id: str, scenario: str, **args: str) -> ChecklistItem:
    return ChecklistItem(
        id=item_id, description=item_id, kind=ChecklistKind.AUTO, scenario=scenario, args=args
    )


def allow_ipv4_loopback(ip: IPv4Address | IPv6Address) -> bool:
    return ip == IPv4Address("127.0.0.1") or is_public_ip(ip)


@pytest.fixture(scope="module")
def port() -> Iterator[int]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_port
    server.shutdown()
    server.server_close()


def make_runner(port: int, watch: ProcessWatch | None = None) -> CheckerRunner:
    guard = UrlGuard(
        resolver=StubResolver({"site.test": [["127.0.0.1"]]}),
        ip_policy=allow_ipv4_loopback,
        allowed_ports=frozenset({80, 443, port}),
    )
    return CheckerRunner(
        guard,
        timeout_seconds=GATE_TIMEOUT_SECONDS,
        step_seconds=3.0,
        lighthouse=False,
        chromium_sandbox=CHROMIUM_SANDBOX_FOR_TESTS,
        on_started=None if watch is None else watch.started,
    )


@pytest.fixture(scope="module")
async def warmed_up(port: int) -> AsyncIterator[None]:
    # The first check pays one-off import and setup costs in this process.
    report = await make_runner(port).run(f"http://site.test:{port}/", [auto("t", "page_loads")])
    assert report.reachable
    yield


@pytest.mark.parametrize(
    ("path", "item", "expect_pass", "evidence"),
    [
        # Channel 1: an uncaught error never leaves the page (init script cancels it).
        ("/uncaught-error", auto("text", "page_has_text", text="gate page"), True, None),
        # Channel 2: pages have no Worker, so no worker error or worker socket.
        ("/worker-error", auto("w", "page_has_text", text="workers: undefined"), True, None),
        # Call-log previews of a 30M-char tag name while the click retries.
        (
            "/overlay",
            auto("form", "form_submits", form_selector="#contact", values="q=hi", success_text="x"),
            False,
            None,
        ),
        # Form POST navigation with a 30 MB body (navigation requests reach Playwright's client).
        ("/post-navigation", auto("text", "page_has_text", text="gate"), False, None),
        # Frame names travel in every frame event.
        ("/iframe-name", auto("text", "page_has_text", text="gate page"), False, RESOURCE_LIMITS),
    ],
)
async def test_hostile_page_cannot_grow_the_worker_and_leaves_no_process(
    port: int,
    warmed_up: None,
    path: str,
    item: ChecklistItem,
    expect_pass: bool,
    evidence: str | None,
) -> None:
    watch = ProcessWatch()
    before = peak_rss_bytes()
    begun = time.monotonic()

    report = await make_runner(port, watch).run(f"http://site.test:{port}{path}", [item])

    elapsed = time.monotonic() - begun
    await watch.stop()
    assert peak_rss_bytes() - before < RSS_GROWTH_LIMIT_BYTES
    assert elapsed < GATE_TIMEOUT_SECONDS
    [result] = report.items
    assert result.passed is expect_pass, result.evidence
    if evidence is not None:
        assert result.evidence == evidence
    assert len(watch.pids) >= 4  # the child, Playwright's Node driver, Chromium and helpers
    assert await watch.survivors() == set()


async def test_self_check_starts_the_real_chromium() -> None:
    runner = CheckerRunner(UrlGuard(), chromium_sandbox=CHROMIUM_SANDBOX_FOR_TESTS)

    assert await runner.self_check() is True
