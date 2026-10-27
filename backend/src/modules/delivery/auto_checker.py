from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import re
import signal
from collections.abc import Mapping, Sequence
from urllib.parse import urlsplit

from beartype import beartype
from playwright.async_api import (
    Browser,
    BrowserContext,
    Page,
    Route,
    WebSocketRoute,
    async_playwright,
)
from playwright.async_api import Error as PlaywrightError
from pydantic import BaseModel, ValidationError

from src.modules.delivery.egress_proxy import BlockedHook, EgressProxy
from src.modules.delivery.exceptions import UnsafeUrl
from src.modules.delivery.scenarios import SCENARIOS, Scenario
from src.modules.delivery.schemas import AutoCheckReport, CheckResult, LighthouseScores
from src.modules.delivery.url_guard import UrlGuard
from src.modules.library.schemas import ChecklistItem, ChecklistKind

logger = logging.getLogger(__name__)

BUDGET_SECONDS = 60.0
STEP_SECONDS = 10.0
SETTLE_MILLISECONDS = 2000
CLOSE_TIMEOUT_SECONDS = 5.0
LIGHTHOUSE_COMMAND = ("npx", "--no-install", "lighthouse")
LIGHTHOUSE_TIMEOUT_SECONDS = 90.0
LIGHTHOUSE_GRACE_SECONDS = 3.0
MAX_LIGHTHOUSE_OUTPUT_BYTES = 32 * 1024 * 1024
LIGHTHOUSE_CATEGORIES = ("performance", "accessibility", "best-practices", "seo")
CHILD_ENV_KEYS = ("PATH", "HOME", "TMPDIR", "LANG", "LC_ALL", "XDG_CACHE_HOME", "CHROME_PATH")
NO_NETWORK_SCHEMES = ("data:", "blob:")
ANY_URL = re.compile(r".*")

# Every browser we launch talks to the network only through the EgressProxy; loopback is not
# exempt, QUIC and WebRTC UDP would bypass an HTTP proxy, and background services are noise.
PROXIED_BROWSER_FLAGS = (
    "--proxy-bypass-list=<-loopback>",
    "--disable-quic",
    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
    "--webrtc-ip-handling-policy=disable_non_proxied_udp",
    "--disable-background-networking",
    "--disable-component-update",
    "--disable-domain-reliability",
    "--disable-sync",
    "--no-pings",
)
# Chrome never resolves names itself, so only the proxy's vetted lookups are ever used. The
# rule has spaces, which Lighthouse's --chrome-flags string cannot carry; there the proxy alone
# decides, which is equivalent because proxied requests are not resolved by Chrome either.
NO_BROWSER_DNS_FLAG = "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1"
DISABLE_WEBRTC_SCRIPT = """
for (const name of ["RTCPeerConnection", "webkitRTCPeerConnection", "RTCDataChannel"]) {
  try { Object.defineProperty(window, name, { value: undefined, configurable: false }); }
  catch (error) {}
}
"""


def _failed(item: ChecklistItem, evidence: str) -> CheckResult:
    return CheckResult(id=item.id, passed=False, evidence=evidence)


def _hosts(targets: list[str]) -> list[str]:
    hosts: set[str] = set()
    for target in targets:
        with contextlib.suppress(ValueError):
            hosts.add((urlsplit(target if "://" in target else f"//{target}").hostname or "?")[:64])
    return sorted(hosts)[:5]


async def _close_page(page: Page) -> None:
    with contextlib.suppress(PlaywrightError):
        await page.close()


async def _close_browser(browser: Browser) -> None:
    with contextlib.suppress(PlaywrightError, TimeoutError):
        async with asyncio.timeout(CLOSE_TIMEOUT_SECONDS):
            await browser.close()


class _LighthouseCategory(BaseModel):
    score: float | None = None


class _LighthouseReport(BaseModel):
    categories: dict[str, _LighthouseCategory]


def _category_score(report: _LighthouseReport, key: str) -> int | None:
    category = report.categories.get(key)
    if category is None or category.score is None or not 0 <= category.score <= 1:
        return None
    return round(category.score * 100)


@beartype
def parse_lighthouse(output: bytes) -> LighthouseScores | None:
    try:
        report = _LighthouseReport.model_validate_json(output)
    except ValidationError:
        return None
    scores = LighthouseScores(
        performance=_category_score(report, "performance"),
        accessibility=_category_score(report, "accessibility"),
        best_practices=_category_score(report, "best-practices"),
        seo=_category_score(report, "seo"),
    )
    if all(score is None for score in scores.model_dump().values()):
        return None
    return scores


def _child_env(chrome_path: str | None) -> dict[str, str]:
    env = {key: value for key in CHILD_ENV_KEYS if (value := os.environ.get(key)) is not None}
    if chrome_path:
        env["CHROME_PATH"] = chrome_path
    return env


async def _read_capped(stream: asyncio.StreamReader, limit: int) -> bytes | None:
    output = bytearray()
    while chunk := await stream.read(65536):
        output += chunk
        if len(output) > limit:
            return None
    return bytes(output)


async def _terminate(process: asyncio.subprocess.Process) -> None:
    # SIGINT first so Lighthouse can shut down the Chrome it launched in its own session.
    if process.returncode is not None:
        return
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGINT)
    with contextlib.suppress(TimeoutError):
        async with asyncio.timeout(LIGHTHOUSE_GRACE_SECONDS):
            await process.wait()
            return
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)
    await process.wait()


@beartype
class LighthouseRunner:
    """Optional Lighthouse scores via the CLI if it is already installed (no new dependency)."""

    def __init__(
        self,
        command: Sequence[str] = LIGHTHOUSE_COMMAND,
        *,
        timeout_seconds: float = LIGHTHOUSE_TIMEOUT_SECONDS,
        max_output_bytes: int = MAX_LIGHTHOUSE_OUTPUT_BYTES,
    ) -> None:
        self._command = tuple(command)
        self._timeout_seconds = timeout_seconds
        self._max_output_bytes = max_output_bytes

    async def run(
        self, url: str, proxy_url: str, *, chrome_path: str | None = None
    ) -> LighthouseScores | None:
        chrome_flags = " ".join(
            ["--headless", f"--proxy-server={proxy_url}", *PROXIED_BROWSER_FLAGS]
        )
        try:
            process = await asyncio.create_subprocess_exec(
                *self._command,
                url,
                "--output=json",
                "--quiet",
                f"--chrome-flags={chrome_flags}",
                f"--only-categories={','.join(LIGHTHOUSE_CATEGORIES)}",
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                env=_child_env(chrome_path),
                start_new_session=True,
            )
        except OSError:
            return None
        try:
            async with asyncio.timeout(self._timeout_seconds):
                if process.stdout is None:
                    return None
                output = await _read_capped(process.stdout, self._max_output_bytes)
                if output is None:
                    logger.warning("Lighthouse output exceeded the size cap; scores skipped")
                    return None
                returncode = await process.wait()
        except TimeoutError:
            logger.warning("Lighthouse timed out; scores skipped")
            return None
        finally:
            await _terminate(process)
        return parse_lighthouse(output) if returncode == 0 else None


DEFAULT_LIGHTHOUSE = LighthouseRunner()


@beartype
class AutoChecker:
    """Runs the deterministic checklist items against a delivered URL in a sandboxed browser.

    Every browser request is checked twice: a context route validates the URL and aborts unsafe
    ones early, and the EgressProxy re-validates it (including redirect hops, which routes never
    see) and pins the connection to the vetted address.
    """

    def __init__(
        self,
        guard: UrlGuard,
        *,
        scenarios: Mapping[str, Scenario] = SCENARIOS,
        lighthouse: LighthouseRunner | None = DEFAULT_LIGHTHOUSE,
        budget_seconds: float = BUDGET_SECONDS,
        step_seconds: float = STEP_SECONDS,
        on_blocked: BlockedHook | None = None,
    ) -> None:
        self._guard = guard
        self._scenarios = scenarios
        self._lighthouse = lighthouse
        self._budget_seconds = budget_seconds
        self._step_seconds = step_seconds
        self._on_blocked = on_blocked

    async def run(self, url: str, checklist: list[ChecklistItem]) -> AutoCheckReport:
        items = [item for item in checklist if item.kind is ChecklistKind.AUTO]
        try:
            await self._guard.validate(url)
        except UnsafeUrl:
            failed = [_failed(item, "url is not allowed") for item in items]
            return AutoCheckReport(reachable=False, items=failed, lighthouse=None)
        blocked: list[str] = []

        def record(target: str) -> None:
            blocked.append(target)
            if self._on_blocked is not None:
                self._on_blocked(target)

        lighthouse: LighthouseScores | None = None
        async with EgressProxy(self._guard, on_blocked=record) as proxy:
            reachable, results, chrome_path = await self._browse(url, items, proxy.url, record)
            if reachable and self._lighthouse is not None:
                lighthouse = await self._lighthouse.run(url, proxy.url, chrome_path=chrome_path)
        if blocked:
            logger.warning(
                "Blocked unsafe requests during a delivery check count=%d hosts=%s",
                len(blocked),
                _hosts(blocked),
            )
        return AutoCheckReport(reachable=reachable, items=results, lighthouse=lighthouse)

    async def _browse(
        self, url: str, items: list[ChecklistItem], proxy_url: str, record: BlockedHook
    ) -> tuple[bool, list[CheckResult], str | None]:
        results: list[CheckResult | None] = [None] * len(items)
        reachable = False
        chrome_path: str | None = None
        try:
            async with asyncio.timeout(self._budget_seconds), async_playwright() as playwright:
                chrome_path = playwright.chromium.executable_path
                browser = await playwright.chromium.launch(
                    headless=True,
                    args=[
                        f"--proxy-server={proxy_url}",
                        *PROXIED_BROWSER_FLAGS,
                        NO_BROWSER_DNS_FLAG,
                    ],
                )
                try:
                    context = await self._new_context(browser, record)
                    reachable = await self._probe(context, url)
                    for index, item in enumerate(items):
                        results[index] = (
                            await self._check(context, url, item)
                            if reachable
                            else _failed(item, "site unreachable")
                        )
                finally:
                    await _close_browser(browser)
        except TimeoutError:
            logger.warning("Delivery check exceeded its time budget of %ss", self._budget_seconds)
        final = [
            result or _failed(item, "time budget exceeded")
            for result, item in zip(results, items, strict=True)
        ]
        return reachable, final, chrome_path

    async def _new_context(self, browser: Browser, record: BlockedHook) -> BrowserContext:
        context = await browser.new_context(
            viewport={"width": 1280, "height": 800},
            java_script_enabled=True,
            service_workers="block",
            accept_downloads=False,
            permissions=[],
        )
        step_ms = self._step_seconds * 1000
        context.set_default_timeout(step_ms)
        context.set_default_navigation_timeout(step_ms)
        await context.add_init_script(DISABLE_WEBRTC_SCRIPT)

        async def guard_request(route: Route) -> None:
            target = route.request.url
            if target.startswith(NO_NETWORK_SCHEMES):
                with contextlib.suppress(PlaywrightError):
                    await route.continue_()
                return
            try:
                await self._guard.validate(target)
            except UnsafeUrl:
                record(target)
                with contextlib.suppress(PlaywrightError):
                    await route.abort("blockedbyclient")
                return
            with contextlib.suppress(PlaywrightError):
                await route.continue_()

        async def refuse_websocket(websocket: WebSocketRoute) -> None:
            record(websocket.url)
            with contextlib.suppress(PlaywrightError):
                await websocket.close()

        await context.route("**/*", guard_request)
        await context.route_web_socket(ANY_URL, refuse_websocket)
        return context

    async def _probe(self, context: BrowserContext, url: str) -> bool:
        page = await context.new_page()
        try:
            response = await page.goto(url, wait_until="load")
            return response is not None and response.status < 400
        except PlaywrightError:
            return False
        finally:
            await _close_page(page)

    async def _check(self, context: BrowserContext, url: str, item: ChecklistItem) -> CheckResult:
        scenario = self._scenarios.get(item.scenario or "")
        if scenario is None:
            return _failed(item, "unknown scenario")
        page = await context.new_page()
        try:
            try:
                await page.goto(url, wait_until="load")
            except PlaywrightError:
                return _failed(item, "page failed to load")
            with contextlib.suppress(PlaywrightError):
                await page.wait_for_load_state("networkidle", timeout=SETTLE_MILLISECONDS)
            try:
                async with asyncio.timeout(self._step_seconds):
                    result = await scenario(page, dict(item.args))
            except TimeoutError:
                return _failed(item, "scenario timed out")
            except Exception:
                logger.exception("Scenario crashed scenario=%s", item.scenario)
                return _failed(item, "scenario error")
            return CheckResult(id=item.id, passed=result.passed, evidence=result.evidence)
        finally:
            await _close_page(page)
