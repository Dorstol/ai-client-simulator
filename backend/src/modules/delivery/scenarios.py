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
FALSY_VALUES = frozenset({"", "0", "false", "off", "no"})
SUBMIT_CONTROLS = 'button[type="submit" i], input[type="submit" i], button:not([type])'
FIELD_KIND_SCRIPT = (
    "(el) => el.tagName.toLowerCase() + '/' + (el.getAttribute('type') || '').toLowerCase()"
)


class _InvalidArgument(Exception):
    def __init__(self, name: str) -> None:
        super().__init__(name)
        self.name = name


def _first_line(error: Exception) -> str:
    return (str(error).strip().splitlines() or [type(error).__name__])[0][:120]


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


def _normalize_text(value: str) -> str:
    return " ".join(value.split()).casefold()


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
    content = (await metas.first.get_attribute("content")) or ""
    if "width=" in content.replace(" ", "").lower():
        return True, "viewport meta sets a width"
    return False, "viewport meta does not set a width"


@_scenario("page_has_text")
async def page_has_text(page: Page, args: dict[str, str]) -> tuple[bool, str]:
    wanted = _normalize_text(_text_argument(args, "text", MAX_TEXT_LENGTH))
    body = page.locator("body")
    if await body.count() == 0:
        return False, "the page has no body"
    if wanted in _normalize_text(await body.inner_text()):
        return True, "text found on the page"
    return False, "text not found on the page"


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
