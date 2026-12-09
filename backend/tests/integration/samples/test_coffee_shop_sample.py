from __future__ import annotations

import threading
from collections.abc import Iterator
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from src.modules.delivery.checker_runner import CheckerRunner
from src.modules.delivery.url_guard import UrlGuard
from src.modules.library.loader import LibraryLoader

from tests.integration.delivery.test_auto_checker import allow_ipv4_loopback, site_resolver
from tests.unit.delivery.conftest import CHROMIUM_SANDBOX_FOR_TESTS

BACKEND = Path(__file__).resolve().parents[3]
SAMPLE_DIR = BACKEND.parent / "samples" / "coffee-shop"
ORDER_SLUG = "coffee-shop-landing"


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        pass


@pytest.fixture
def sample_port() -> Iterator[int]:
    assert (SAMPLE_DIR / "index.html").is_file(), f"missing {SAMPLE_DIR}/index.html"
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0), partial(_QuietHandler, directory=str(SAMPLE_DIR))
    )
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_port
    server.shutdown()
    server.server_close()


async def test_sample_passes_every_auto_check(sample_port: int) -> None:
    order = next(
        e for e in LibraryLoader().load_dir(BACKEND / "library" / "orders") if e.slug == ORDER_SLUG
    )
    guard = UrlGuard(
        resolver=site_resolver(),
        ip_policy=allow_ipv4_loopback,
        allowed_ports=frozenset({80, 443, sample_port}),
    )
    runner = CheckerRunner(guard, lighthouse=False, chromium_sandbox=CHROMIUM_SANDBOX_FOR_TESTS)

    report = await runner.run(f"http://site.test:{sample_port}/", order.checklist)

    assert report.reachable
    assert [(item.id, item.passed, item.evidence) for item in report.items if not item.passed] == []
    assert len(report.items) == 6
