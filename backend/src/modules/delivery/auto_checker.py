from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import signal
import time
from collections.abc import Callable, Mapping, Sequence

from beartype import beartype
from playwright.async_api import Browser, BrowserContext, Page, Playwright, async_playwright
from playwright.async_api import Error as PlaywrightError
from pydantic import BaseModel, ValidationError

from src.modules.delivery.checker_protocol import BUDGET_SECONDS, STEP_SECONDS
from src.modules.delivery.exceptions import BrowserUnavailable
from src.modules.delivery.scenarios import SCENARIOS, SETTLE_MILLISECONDS, Scenario
from src.modules.delivery.schemas import AutoCheckReport, CheckResult, LighthouseScores
from src.modules.library.schemas import ChecklistItem, ChecklistKind

logger = logging.getLogger(__name__)

CLOSE_TIMEOUT_SECONDS = 5.0
LIGHTHOUSE_COMMAND = ("npx", "--no-install", "lighthouse")
LIGHTHOUSE_TIMEOUT_SECONDS = 90.0
LIGHTHOUSE_GRACE_SECONDS = 3.0
# Lighthouse must stop on its own (SIGINT, then SIGKILL of its process group) before the
# runner's deadline, because its Chrome is started detached and a hard kill could orphan it.
LIGHTHOUSE_DEADLINE_MARGIN_SECONDS = 10.0
MIN_LIGHTHOUSE_SECONDS = 20.0
MAX_LIGHTHOUSE_OUTPUT_BYTES = 32 * 1024 * 1024
LIGHTHOUSE_CATEGORIES = ("performance", "accessibility", "best-practices", "seo")
CHILD_ENV_KEYS = ("PATH", "HOME", "TMPDIR", "LANG", "LC_ALL", "XDG_CACHE_HOME", "CHROME_PATH")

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
# Per-renderer V8 heap and renderer count for the checked page; the runner's timeout and
# process-group kill bound the rest of the browser.
BROWSER_RESOURCE_FLAGS = ("--js-flags=--max-old-space-size=256", "--renderer-process-limit=2")
# Playwright disables popup blocking by default; checked pages get Chrome's normal blocking.
IGNORED_DEFAULT_ARGS = ["--disable-popup-blocking"]
# Runs in every frame before page scripts, with built-ins captured before the page can replace
# them. Uncaught errors and rejections are cancelled, so Chrome does not report them and
# Playwright does not copy their (page-sized) text to its client. Workers are removed: their
# errors and sockets cannot be reached from a page init script. WebRTC and WebTransport use UDP,
# which an HTTP proxy cannot carry, and an open WebSocket makes Playwright copy every frame.
CONTAIN_PAGE_SCRIPT = """
(() => {
  const apply = Reflect.apply;
  const preventDefault = Event.prototype.preventDefault;
  const cancel = (event) => { apply(preventDefault, event, []); };
  const listen = EventTarget.prototype.addEventListener;
  apply(listen, window, ["error", cancel, true]);
  apply(listen, window, ["unhandledrejection", cancel, true]);
  for (const name of [
    "Worker", "SharedWorker",
    "RTCPeerConnection", "webkitRTCPeerConnection", "RTCDataChannel",
    "WebSocket", "WebSocketStream", "WebTransport",
  ]) {
    try {
      Object.defineProperty(window, name, {
        value: undefined, writable: false, configurable: false,
      });
    } catch (error) {}
  }
})();
"""


def _failed(item: ChecklistItem, evidence: str) -> CheckResult:
    return CheckResult(id=item.id, passed=False, evidence=evidence)


async def _close_page(page: Page) -> None:
    with contextlib.suppress(PlaywrightError):
        await page.close()


async def _close_browser(browser: Browser) -> None:
    with contextlib.suppress(PlaywrightError, TimeoutError):
        async with asyncio.timeout(CLOSE_TIMEOUT_SECONDS):
            await browser.close()


async def _start_playwright(stack: contextlib.AsyncExitStack) -> Playwright:
    try:
        return await stack.enter_async_context(async_playwright())
    except Exception as error:
        raise BrowserUnavailable(f"Playwright could not start: {error}") from error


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
        self,
        url: str,
        proxy_url: str,
        *,
        chrome_path: str | None = None,
        timeout_seconds: float | None = None,
    ) -> LighthouseScores | None:
        limit = self._timeout_seconds
        if timeout_seconds is not None:
            limit = min(limit, timeout_seconds)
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
            async with asyncio.timeout(limit):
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

    This is the child-side half of a check and only checker_child runs it (Ruling 25): the
    Playwright client parses every driver message in the process that drives the browser, so
    that process must be expendable. Other code calls CheckerRunner. All browser traffic goes
    through the runner's EgressProxy at proxy_url. There is deliberately no Playwright request
    route, which would copy every request, body included, into this process.
    on_browser_started runs once Chromium and the driver are up (the child caps its own memory
    there) and on_browser_closed after both are gone, before Lighthouse starts.
    """

    def __init__(
        self,
        *,
        scenarios: Mapping[str, Scenario] = SCENARIOS,
        lighthouse: LighthouseRunner | None = DEFAULT_LIGHTHOUSE,
        budget_seconds: float = BUDGET_SECONDS,
        step_seconds: float = STEP_SECONDS,
        chromium_sandbox: bool = True,
        on_browser_started: Callable[[], None] | None = None,
        on_browser_closed: Callable[[], None] | None = None,
    ) -> None:
        self._scenarios = scenarios
        self._lighthouse = lighthouse
        self._budget_seconds = budget_seconds
        self._step_seconds = step_seconds
        self._chromium_sandbox = chromium_sandbox
        self._on_browser_started = on_browser_started
        self._on_browser_closed = on_browser_closed

    async def run(
        self,
        url: str,
        checklist: list[ChecklistItem],
        proxy_url: str,
        *,
        deadline_seconds: float | None = None,
    ) -> AutoCheckReport:
        started = time.monotonic()
        items = [item for item in checklist if item.kind is ChecklistKind.AUTO]
        reachable, results, chrome_path = await self._browse(url, items, proxy_url)
        lighthouse: LighthouseScores | None = None
        remaining = LIGHTHOUSE_TIMEOUT_SECONDS
        if deadline_seconds is not None:
            elapsed = time.monotonic() - started
            remaining = deadline_seconds - elapsed - LIGHTHOUSE_DEADLINE_MARGIN_SECONDS
        if reachable and self._lighthouse is not None and remaining >= MIN_LIGHTHOUSE_SECONDS:
            lighthouse = await self._lighthouse.run(
                url, proxy_url, chrome_path=chrome_path, timeout_seconds=remaining
            )
        return AutoCheckReport(reachable=reachable, items=results, lighthouse=lighthouse)

    async def _browse(
        self, url: str, items: list[ChecklistItem], proxy_url: str
    ) -> tuple[bool, list[CheckResult], str | None]:
        results: list[CheckResult | None] = [None] * len(items)
        reachable = False
        chrome_path: str | None = None
        try:
            async with (
                asyncio.timeout(self._budget_seconds),
                contextlib.AsyncExitStack() as stack,
            ):
                playwright = await _start_playwright(stack)
                chrome_path = playwright.chromium.executable_path
                browser = await self._launch(playwright, proxy_url)
                try:
                    if self._on_browser_started is not None:
                        self._on_browser_started()
                    context = await self._new_context(browser)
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
        finally:
            if self._on_browser_closed is not None:
                self._on_browser_closed()
        final = [
            result or _failed(item, "time budget exceeded")
            for result, item in zip(results, items, strict=True)
        ]
        return reachable, final, chrome_path

    async def self_check(self) -> None:
        """Start Playwright and Chromium with the checks' launch options, then close them."""
        async with contextlib.AsyncExitStack() as stack:
            playwright = await _start_playwright(stack)
            browser = await self._launch(playwright, None)
            await _close_browser(browser)

    async def _launch(self, playwright: Playwright, proxy_url: str | None) -> Browser:
        proxy = [] if proxy_url is None else [f"--proxy-server={proxy_url}"]
        try:
            return await playwright.chromium.launch(
                headless=True,
                chromium_sandbox=self._chromium_sandbox,
                ignore_default_args=IGNORED_DEFAULT_ARGS,
                args=[
                    *proxy,
                    *PROXIED_BROWSER_FLAGS,
                    NO_BROWSER_DNS_FLAG,
                    *BROWSER_RESOURCE_FLAGS,
                ],
            )
        except Exception as error:
            raise BrowserUnavailable(f"Chromium could not start: {error}") from error

    async def _new_context(self, browser: Browser) -> BrowserContext:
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
        await context.add_init_script(CONTAIN_PAGE_SCRIPT)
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
