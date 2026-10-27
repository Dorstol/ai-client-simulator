from __future__ import annotations

from collections.abc import Awaitable, Callable

from beartype import beartype
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Locator, Page
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from src.modules.delivery.schemas import CheckResult

Scenario = Callable[[Page, dict[str, str]], Awaitable[CheckResult]]
ScenarioBody = Callable[[Page, dict[str, str]], Awaitable[tuple[bool, str]]]

MAX_SELECTOR_LENGTH = 200
MAX_TEXT_LENGTH = 500
MAX_FIELD_NAME_LENGTH = 100
MAX_FORM_FIELDS = 20
# A hostile page controls its size; matching runs in the page and only booleans or capped
# strings cross into the worker. Text beyond the first 200 000 rendered characters is ignored.
MAX_PAGE_TEXT_CHARS = 200_000
MAX_ATTRIBUTE_CHARS = 4096
MAX_ERROR_CHARS = 1000
FALSY_VALUES = frozenset({"", "0", "false", "off", "no"})
SUBMIT_CONTROLS = 'button[type="submit" i], input[type="submit" i], button:not([type])'
FIELD_KIND_SCRIPT = (
    "(el) => el.tagName.toLowerCase().slice(0, 16) + '/'"
    " + (el.getAttribute('type') || '').slice(0, 16).toLowerCase()"
)
PAGE_HAS_TEXT_SCRIPT = """([wanted, limit]) => {
  const body = document.body;
  if (!body) return null;
  const normalize = (value) => value.replace(/\\s+/g, " ").trim().toLowerCase();
  return normalize(body.innerText.slice(0, limit)).includes(normalize(wanted));
}"""


class _InvalidArgument(Exception):
    def __init__(self, name: str) -> None:
        super().__init__(name)
        self.name = name


def _first_line(error: Exception) -> str:
    message = str(error)[:MAX_ERROR_CHARS].strip()
    return (message.splitlines() or [type(error).__name__])[0][:120]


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


async def _fill(form: Locator, name: str, value: str) -> bool:
    fields = form.locator(f'[name="{_css_string(name)}"]')
    if await fields.count() == 0:
        return False
    field = fields.first
    kind: object = await field.evaluate(FIELD_KIND_SCRIPT)
    if kind == "input/radio":
        await form.locator(f'[name="{_css_string(name)}"][value="{_css_string(value)}"]').check()
    elif kind == "input/checkbox":
        if value.strip().lower() in FALSY_VALUES:
            await field.uncheck()
        else:
            await field.check()
    elif isinstance(kind, str) and kind.startswith("select/"):
        await field.select_option(value)
    else:
        await field.fill(value)
    return True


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
    metas = page.locator('meta[name="viewport" i]')
    if await metas.count() == 0:
        return False, "no viewport meta tag"
    content: object = await metas.first.evaluate(
        "(el, limit) => (el.getAttribute('content') || '').slice(0, limit)", MAX_ATTRIBUTE_CHARS
    )
    if isinstance(content, str) and "width=" in content.replace(" ", "").lower():
        return True, "viewport meta sets a width"
    return False, "viewport meta does not set a width"


@_scenario("page_has_text")
async def page_has_text(page: Page, args: dict[str, str]) -> tuple[bool, str]:
    wanted = _text_argument(args, "text", MAX_TEXT_LENGTH)
    found: object = await page.evaluate(PAGE_HAS_TEXT_SCRIPT, [wanted, MAX_PAGE_TEXT_CHARS])
    if found is None:
        return False, "the page has no body"
    if found is True:
        return True, "text found on the page"
    return False, "text not found in the first 200000 characters of the page"


@_scenario("element_exists")
async def element_exists(page: Page, args: dict[str, str]) -> tuple[bool, str]:
    selector = _text_argument(args, "selector", MAX_SELECTOR_LENGTH)
    count = await page.locator(selector).count()
    return count > 0, f"{count} element(s) matched"


@_scenario("form_submits")
async def form_submits(page: Page, args: dict[str, str]) -> tuple[bool, str]:
    form_selector = _text_argument(args, "form_selector", MAX_SELECTOR_LENGTH)
    success_text = _text_argument(args, "success_text", MAX_TEXT_LENGTH)
    values = _parse_form_values(args.get("values", ""))
    forms = page.locator(form_selector)
    if await forms.count() == 0:
        return False, "form not found"
    form = forms.first
    for name, value in values:
        if not await _fill(form, name, value):
            return False, f"field not found: {name[:50]}"
    submit_controls = form.locator(SUBMIT_CONTROLS)
    if await submit_controls.count() > 0:
        await submit_controls.first.click()
    else:
        await form.evaluate("(form) => form.requestSubmit()")
    try:
        await page.get_by_text(success_text).first.wait_for(state="visible")
    except PlaywrightTimeoutError:
        return False, "success text did not appear after submitting"
    return True, "success text appeared after submitting"


SCENARIOS: dict[str, Scenario] = {
    "page_loads": page_loads,
    "has_viewport_meta": has_viewport_meta,
    "page_has_text": page_has_text,
    "element_exists": element_exists,
    "form_submits": form_submits,
}
