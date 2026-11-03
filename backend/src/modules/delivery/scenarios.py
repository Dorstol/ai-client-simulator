from __future__ import annotations

import asyncio
import contextlib
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol, cast

from beartype import beartype
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Locator, Page, ViewportSize
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from src.modules.delivery.schemas import CheckResult

Scenario = Callable[[Page, dict[str, str]], Awaitable[CheckResult]]
ScenarioBody = Callable[[Page, dict[str, str]], Awaitable[tuple[bool, str]]]

MAX_SELECTOR_LENGTH = 200
MAX_TEXT_LENGTH = 500
MAX_FIELD_NAME_LENGTH = 100
MAX_FORM_FIELDS = 20
# Text beyond the first 200 000 rendered characters is ignored, which bounds the work per check.
MAX_PAGE_TEXT_CHARS = 200_000
MAX_ATTRIBUTE_CHARS = 4096
MAX_ERROR_CHARS = 1000
FALSY_VALUES = frozenset({"", "0", "false", "off", "no"})
SUBMIT_CONTROLS = 'button[type="submit" i], input[type="submit" i], button:not([type])'
RADIO = 'input[type="radio" i]'
CHECKBOX = 'input[type="checkbox" i]'
SELECT = "select"
MOBILE_VIEWPORT: ViewportSize = {"width": 375, "height": 812}
# Layout rounding can leave a fitting page one pixel wider than the screen.
OVERFLOW_TOLERANCE_PX = 1
CLICK_STATES = frozenset({"visible", "hidden"})
SHOWN_CHECK_MS = 1000
# Explicit and below the 10 s step, so a failed reveal reports its own reason.
REVEAL_TIMEOUT_SECONDS = 5.0
REVEAL_POLL_SECONDS = 0.2
# Bounds the text the reveal script reads per call; nested matches read their text again.
MAX_TEXT_SCAN_CHARS = 4_000_000
SETTLE_MILLISECONDS = 2000
# Playwright evaluates _react and _vue selectors in the page's own JS world; every other engine
# runs in its isolated utility world, out of reach of page scripts.
PAGE_WORLD_ENGINES = re.compile(r"_(?:react|vue)\s*=")
PRIVATE_WORLD_NAME = "delivery-checker"

# Status codes, the only values our page scripts return.
OK = 1
NOT_MATCHED = 0
NOT_FOUND = -1
SCRIPT_FAILED = -2

# Every script below runs in a private isolated JS world (see _run_privately), catches its own
# errors and returns one of the status codes, so the page cannot change the type or size of
# what these scripts return. That closes only this channel: Playwright also sends page-sized
# data on its own (uncaught errors, navigation request bodies, frame names, call-log element
# previews), which is why checks run in CheckerRunner's resource-bounded child process.
PAGE_HAS_TEXT_SCRIPT = """function (wanted, limit) {
  try {
    const body = document.body;
    if (!body) return -1;
    const normalize = (value) => value.replace(/\\s+/g, " ").trim().toLowerCase();
    return normalize(body.innerText.slice(0, limit)).includes(normalize(wanted)) ? 1 : 0;
  } catch (error) {
    return -2;
  }
}"""
VIEWPORT_SCRIPT = """function (limit) {
  try {
    const meta = document.querySelector('meta[name="viewport" i]');
    if (!meta) return -1;
    const content = (meta.getAttribute("content") || "").slice(0, limit);
    return content.replace(/ /g, "").toLowerCase().includes("width=") ? 1 : 0;
  } catch (error) {
    return -2;
  }
}"""
# The private world cannot see Playwright's elements, so it finds the form (and field) again with
# querySelectorAll and only acts when the match count equals Playwright's: then the first matches
# are the same element. Selectors Playwright alone understands are reported as not found.
SELECT_OPTION_SCRIPT = """function (formSelector, formCount, fieldSelector, fieldCount, value) {
  try {
    const forms = document.querySelectorAll(formSelector);
    if (forms.length !== formCount) return -1;
    const fields = forms[0].querySelectorAll(fieldSelector);
    if (fields.length !== fieldCount || !(fields[0] instanceof HTMLSelectElement)) return -1;
    const select = fields[0];
    const normalize = (text) => text.replace(/\\s+/g, " ").trim();
    const label = normalize(value);
    const option = Array.from(select.options).find(
      (candidate) => candidate.value === value || normalize(candidate.label) === label
    );
    if (!option || option.disabled || select.disabled) return 0;
    for (const candidate of select.options) candidate.selected = candidate === option;
    select.dispatchEvent(new Event("input", { bubbles: true, composed: true }));
    select.dispatchEvent(new Event("change", { bubbles: true }));
    return 1;
  } catch (error) {
    return -2;
  }
}"""
HORIZONTAL_OVERFLOW_SCRIPT = """function (tolerance) {
  try {
    const root = document.scrollingElement || document.documentElement;
    if (!root) return -1;
    return root.scrollWidth <= root.clientWidth + tolerance ? 1 : 0;
  } catch (error) {
    return -2;
  }
}"""
# Shown means rendered and not clipped away: no display: none, visibility: hidden or opacity: 0
# on the element or its ancestors, and some area left inside every overflow: hidden/clip
# ancestor (a collapsed accordion leaves none). Hit-testing is deliberately absent, so overlays
# such as a cart drawer's backdrop and pointer-events: none do not hide text.
TEXT_SHOWN_SCRIPT = """function (wanted, budget) {
  try {
    const body = document.body;
    if (!body) return -1;
    const skipped = new Set(["SCRIPT", "STYLE", "TEMPLATE", "NOSCRIPT"]);
    const normalize = (value) => value.replace(/\\s+/g, " ").trim().toLowerCase();
    const target = normalize(wanted);
    let spent = 0;
    const contains = (text) => {
      spent += text.length;
      if (spent > budget) throw new Error("text budget exceeded");
      return normalize(text).includes(target);
    };
    const holds = (element) => !skipped.has(element.tagName) && contains(element.textContent || "");
    const ownText = (element) => {
      let text = "";
      for (const node of element.childNodes) {
        if (node.nodeType === Node.TEXT_NODE) text += node.data;
        else if (node.nodeType === Node.ELEMENT_NODE && !skipped.has(node.tagName)) {
          text += node.textContent || "";
        }
      }
      return text;
    };
    const clips = (overflow) => overflow === "hidden" || overflow === "clip";
    const shown = (element) => {
      if (!element.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true })) return false;
      const rect = element.getBoundingClientRect();
      let { left, top, right, bottom } = rect;
      if (right - left < 2 || bottom - top < 2) return false;
      let fixed = false;
      for (let node = element; node; node = node.parentElement) {
        const style = getComputedStyle(node);
        if (node !== element) {
          const box = node.getBoundingClientRect();
          const x = box.left + node.clientLeft;
          const y = box.top + node.clientTop;
          if (clips(style.overflowX)) {
            left = Math.max(left, x);
            right = Math.min(right, x + node.clientWidth);
          }
          if (clips(style.overflowY)) {
            top = Math.max(top, y);
            bottom = Math.min(bottom, y + node.clientHeight);
          }
          if (right - left < 1 || bottom - top < 1) return false;
        }
        if (style.position === "fixed") {
          fixed = true;
          break;
        }
      }
      if (fixed) return right > 0 && bottom > 0 && left < innerWidth && top < innerHeight;
      return right + scrollX > 0 && bottom + scrollY > 0;
    };
    const pending = [body];
    while (pending.length > 0) {
      const element = pending.pop();
      const inner = Array.from(element.children).filter(holds);
      if (inner.length > 0) pending.push(...inner);
      else if (contains(ownText(element)) && shown(element)) return 1;
    }
    return 0;
  } catch (error) {
    return -2;
  }
}"""
REQUEST_SUBMIT_SCRIPT = """function (formSelector, formCount) {
  try {
    const forms = document.querySelectorAll(formSelector);
    if (forms.length !== formCount) return -1;
    if (!(forms[0] instanceof HTMLFormElement)) return 0;
    forms[0].requestSubmit();
    return 1;
  } catch (error) {
    return -2;
  }
}"""


class _InvalidArgument(Exception):
    def __init__(self, name: str) -> None:
        super().__init__(name)
        self.name = name


class _CdpSession(Protocol):
    # Playwright types CDPSession.send with a bare Dict; this is the part we use, typed.
    async def send(self, method: str, params: dict[str, object] | None = None) -> object: ...

    async def detach(self) -> None: ...


@dataclass(frozen=True)
class _Form:
    selector: str
    count: int
    locator: Locator


def _first_line(error: Exception) -> str:
    # By now the message is already in this (child) process; this only keeps evidence short.
    # Messages can carry page data (Playwright's call log previews elements); the transport
    # guard and the child's limits bound their size, not this function.
    message = error.args[0] if error.args and isinstance(error.args[0], str) else ""
    head = message[:MAX_ERROR_CHARS].strip()
    return (head.splitlines() or [type(error).__name__])[0][:120]


def _scenario(name: str) -> Callable[[ScenarioBody], Scenario]:
    """Turn argument and browser errors into failed results: a scenario never raises."""

    def decorate(body: ScenarioBody) -> Scenario:
        @beartype
        async def run(page: Page, args: dict[str, str]) -> CheckResult:
            try:
                passed, evidence = await body(page, args)
            except _InvalidArgument as error:
                return CheckResult(
                    id=name, passed=False, evidence=f"invalid argument: {error.name}"
                )
            except PlaywrightTimeoutError:
                return CheckResult(id=name, passed=False, evidence="timed out")
            except PlaywrightError as error:
                return CheckResult(
                    id=name, passed=False, evidence=f"browser error: {_first_line(error)}"
                )
            return CheckResult(id=name, passed=passed, evidence=evidence)

        run.__name__ = name
        return run

    return decorate


def _text_argument(args: dict[str, str], name: str, max_length: int) -> str:
    value = args.get(name, "").strip()
    if not value or len(value) > max_length:
        raise _InvalidArgument(name)
    return value


def _selector_argument(args: dict[str, str], name: str) -> str:
    selector = _text_argument(args, name, MAX_SELECTOR_LENGTH)
    if PAGE_WORLD_ENGINES.search(selector):
        raise _InvalidArgument(name)
    return selector


def _parse_form_values(raw: str) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    for segment in raw.split(";"):
        if not segment.strip():
            continue
        name, separator, value = segment.partition("=")
        name = name.strip()
        if not separator or not name or len(name) > MAX_FIELD_NAME_LENGTH:
            raise _InvalidArgument("values")
        pairs.append((name, value))
    if len(pairs) > MAX_FORM_FIELDS:
        raise _InvalidArgument("values")
    return pairs


def _css_string(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\a ")


def _member(value: object, key: str) -> object:
    if isinstance(value, dict):
        return cast(dict[str, object], value).get(key)
    return None


async def _run_privately(page: Page, script: str, *args: str | int) -> int:
    """Run one of our scripts in a new isolated JS world of the page's main frame.

    Page scripts share the DOM with that world but none of its JS objects, so they cannot replace
    the built-ins the script uses, the value it returns or the errors it throws. Playwright's own
    evaluate runs in the page's world and its wrapper calls globalThis.eval, which the page owns,
    so it is never used here. Chrome caps the target info read below (2 MiB URL, 4096-char title).
    """
    session = cast(_CdpSession, await page.context.new_cdp_session(page))
    try:
        target = await session.send("Target.getTargetInfo")
        frame_id = _member(_member(target, "targetInfo"), "targetId")
        if not isinstance(frame_id, str):
            return SCRIPT_FAILED
        world = await session.send(
            "Page.createIsolatedWorld", {"frameId": frame_id, "worldName": PRIVATE_WORLD_NAME}
        )
        response = await session.send(
            "Runtime.callFunctionOn",
            {
                "functionDeclaration": script,
                "executionContextId": _member(world, "executionContextId"),
                "arguments": [{"value": arg} for arg in args],
                "returnByValue": True,
                "silent": True,
            },
        )
    finally:
        with contextlib.suppress(PlaywrightError):
            await session.detach()
    value = _member(_member(response, "result"), "value")
    if type(value) is int and SCRIPT_FAILED <= value <= OK:
        return value
    return SCRIPT_FAILED


async def _is_kind(field: Locator, form: Locator, css: str) -> bool:
    # Counted by Playwright in its isolated world: an int is all that comes back.
    return await field.and_(form.locator(css)).count() > 0


async def _fill(page: Page, form: _Form, name: str, value: str) -> str | None:
    field_selector = f'[name="{_css_string(name)}"]'
    fields = form.locator.locator(field_selector)
    field_count = await fields.count()
    if field_count == 0:
        return f"field not found: {name[:50]}"
    field = fields.first
    if await _is_kind(field, form.locator, RADIO):
        await form.locator.locator(f'{field_selector}[value="{_css_string(value)}"]').check()
    elif await _is_kind(field, form.locator, CHECKBOX):
        if value.strip().lower() in FALSY_VALUES:
            await field.uncheck()
        else:
            await field.check()
    elif await _is_kind(field, form.locator, SELECT):
        # Playwright's select_option returns the selected options' values, which the page sets.
        status = await _run_privately(
            page,
            SELECT_OPTION_SCRIPT,
            form.selector,
            form.count,
            field_selector,
            field_count,
            value,
        )
        if status != OK:
            return f"option not selected: {name[:50]}"
    else:
        await field.fill(value)
    return None


async def _shown(target: Locator, timeout_ms: float | None = None) -> bool:
    """Wait until a person could see the target: a trial click hit-tests it after scrolling.

    Playwright's own visibility test only needs a non-empty box, so text inside a collapsed
    ancestor (max-height: 0 with overflow: hidden, the usual accordion) would count as visible.
    """
    try:
        await target.click(trial=True, timeout=timeout_ms)
    except PlaywrightTimeoutError:
        return False
    return True


async def _text_shown(page: Page, wanted: str) -> int:
    return await _run_privately(page, TEXT_SHOWN_SCRIPT, wanted, MAX_TEXT_SCAN_CHARS)


async def _wait_for_text(page: Page, wanted: str, *, shown: bool) -> bool | None:
    """Poll until the text is (or is no longer) shown; None when the page text is unreadable."""
    deadline = time.monotonic() + REVEAL_TIMEOUT_SECONDS
    while True:
        status = await _text_shown(page, wanted)
        if status == SCRIPT_FAILED:
            return None
        if (status == OK) is shown:
            return True
        if time.monotonic() >= deadline:
            return False
        await asyncio.sleep(REVEAL_POLL_SECONDS)


async def _request_submit(page: Page, form: _Form) -> str | None:
    status = await _run_privately(page, REQUEST_SUBMIT_SCRIPT, form.selector, form.count)
    if status == OK:
        return None
    if status == NOT_MATCHED:
        return "the form selector matched an element that is not a form"
    return "the form could not be submitted: no submit control and no CSS form selector"


@_scenario("page_loads")
async def page_loads(page: Page, args: dict[str, str]) -> tuple[bool, str]:
    if not page.url.startswith(("http://", "https://")):
        return False, "no page was loaded"
    response = await page.reload(wait_until="load")
    if response is None:
        return False, "the main document returned no response"
    return response.status < 400, f"main document returned HTTP {response.status}"


@_scenario("has_viewport_meta")
async def has_viewport_meta(page: Page, args: dict[str, str]) -> tuple[bool, str]:
    status = await _run_privately(page, VIEWPORT_SCRIPT, MAX_ATTRIBUTE_CHARS)
    if status == OK:
        return True, "viewport meta sets a width"
    if status == NOT_FOUND:
        return False, "no viewport meta tag"
    if status == NOT_MATCHED:
        return False, "viewport meta does not set a width"
    return False, "could not read the viewport meta tag"


@_scenario("page_has_text")
async def page_has_text(page: Page, args: dict[str, str]) -> tuple[bool, str]:
    wanted = _text_argument(args, "text", MAX_TEXT_LENGTH)
    status = await _run_privately(page, PAGE_HAS_TEXT_SCRIPT, wanted, MAX_PAGE_TEXT_CHARS)
    if status == OK:
        return True, "text found on the page"
    if status == NOT_FOUND:
        return False, "the page has no body"
    if status == NOT_MATCHED:
        return False, "text not found in the first 200000 characters of the page"
    return False, "could not read the page text"


@_scenario("element_exists")
async def element_exists(page: Page, args: dict[str, str]) -> tuple[bool, str]:
    selector = _selector_argument(args, "selector")
    count = await page.locator(selector).count()
    return count > 0, f"{count} element(s) matched"


@_scenario("form_submits")
async def form_submits(page: Page, args: dict[str, str]) -> tuple[bool, str]:
    form_selector = _selector_argument(args, "form_selector")
    success_text = _text_argument(args, "success_text", MAX_TEXT_LENGTH)
    values = _parse_form_values(args.get("values", ""))
    forms = page.locator(form_selector)
    form_count = await forms.count()
    if form_count == 0:
        return False, "form not found"
    form = _Form(selector=form_selector, count=form_count, locator=forms.first)
    for name, value in values:
        failure = await _fill(page, form, name, value)
        if failure is not None:
            return False, failure
    submit_controls = form.locator.locator(SUBMIT_CONTROLS)
    if await submit_controls.count() > 0:
        await submit_controls.first.click()
    elif (failure := await _request_submit(page, form)) is not None:
        return False, failure
    try:
        await page.get_by_text(success_text).first.wait_for(state="visible")
    except PlaywrightTimeoutError:
        return False, "success text did not appear after submitting"
    return True, "success text appeared after submitting"


@_scenario("no_horizontal_scroll")
async def no_horizontal_scroll(page: Page, args: dict[str, str]) -> tuple[bool, str]:
    if not page.url.startswith(("http://", "https://")):
        return False, "no page was loaded"
    await page.set_viewport_size(MOBILE_VIEWPORT)
    # A fresh load at phone width, so scripts that pick a layout from the window size run too.
    await page.reload(wait_until="load")
    with contextlib.suppress(PlaywrightError):
        await page.wait_for_load_state("networkidle", timeout=SETTLE_MILLISECONDS)
    status = await _run_privately(page, HORIZONTAL_OVERFLOW_SCRIPT, OVERFLOW_TOLERANCE_PX)
    width = MOBILE_VIEWPORT["width"]
    if status == OK:
        return True, f"the page fits a {width}px wide phone screen"
    if status == NOT_MATCHED:
        return False, f"the page is wider than a {width}px phone screen and scrolls sideways"
    return False, "could not measure the page width"


@_scenario("click_changes_text")
async def click_changes_text(page: Page, args: dict[str, str]) -> tuple[bool, str]:
    selector = _selector_argument(args, "selector")
    wanted = _text_argument(args, "text", MAX_TEXT_LENGTH)
    state = args.get("state", "visible")
    if state not in CLICK_STATES:
        raise _InvalidArgument("state")
    if state == "visible":
        matches = page.get_by_text(wanted).filter(visible=True).first
        if await _shown(matches, SHOWN_CHECK_MS):
            return False, "the text was already shown before the click"
    else:
        status = await _text_shown(page, wanted)
        if status == SCRIPT_FAILED:
            return False, "could not read the page text"
        if status != OK:
            return False, "the text was not shown before the click"
    targets = page.locator(selector).filter(visible=True)
    if await targets.count() == 0:
        return False, "no visible element matched the selector to click"
    await targets.first.click()
    changed = await _wait_for_text(page, wanted, shown=state == "visible")
    if changed is None:
        return False, "could not read the page text"
    if state == "visible":
        if not changed:
            return False, "the text did not appear after the click"
        return True, "the text appeared after the click"
    if not changed:
        return False, "the text was still shown after the click"
    return True, "the text disappeared after the click"


SCENARIOS: dict[str, Scenario] = {
    "page_loads": page_loads,
    "has_viewport_meta": has_viewport_meta,
    "page_has_text": page_has_text,
    "element_exists": element_exists,
    "form_submits": form_submits,
    "no_horizontal_scroll": no_horizontal_scroll,
    "click_changes_text": click_changes_text,
}
