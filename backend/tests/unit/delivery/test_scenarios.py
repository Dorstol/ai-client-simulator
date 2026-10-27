from __future__ import annotations

import time
from collections.abc import AsyncIterator

import pytest
from playwright.async_api import Browser, Page, Route, async_playwright
from src.modules.delivery.scenarios import (
    MAX_ATTRIBUTE_CHARS,
    MAX_PAGE_TEXT_CHARS,
    SCENARIOS,
    element_exists,
    form_submits,
    has_viewport_meta,
    page_has_text,
    page_loads,
)
from src.modules.delivery.schemas import EVIDENCE_LIMIT, CheckResult

FIXTURE_URL = "http://fixture.test/"
VIEWPORT = '<meta name="viewport" content="width=device-width, initial-scale=1">'


@pytest.fixture(scope="module")
async def browser() -> AsyncIterator[Browser]:
    async with async_playwright() as playwright:
        launched = await playwright.chromium.launch(headless=True)
        yield launched
        await launched.close()


async def refuse_network(route: Route) -> None:
    await route.abort()


@pytest.fixture
async def page(browser: Browser) -> AsyncIterator[Page]:
    context = await browser.new_context()
    await context.route("**/*", refuse_network)
    opened = await context.new_page()
    opened.set_default_timeout(1500)
    yield opened
    await context.close()


async def serve(page: Page, status: int, body: str) -> None:
    async def fulfill(route: Route) -> None:
        await route.fulfill(status=status, content_type="text/html", body=body)

    await page.route(f"{FIXTURE_URL}**", fulfill)


def test_scenario_registry_has_exactly_the_initial_set() -> None:
    assert set(SCENARIOS) == {
        "page_loads",
        "has_viewport_meta",
        "page_has_text",
        "element_exists",
        "form_submits",
    }


def test_check_result_truncates_evidence() -> None:
    result = CheckResult(id="x", passed=True, evidence="e" * 1000)

    assert len(result.evidence) == EVIDENCE_LIMIT == 300


async def test_page_loads_passes_for_successful_document(page: Page) -> None:
    await serve(page, 200, "<p>ok</p>")
    await page.goto(FIXTURE_URL)

    result = await page_loads(page, {})

    assert result.passed
    assert "200" in result.evidence


async def test_page_loads_fails_for_error_status(page: Page) -> None:
    await serve(page, 500, "<p>boom</p>")
    await page.goto(FIXTURE_URL)

    result = await page_loads(page, {})

    assert not result.passed
    assert "500" in result.evidence


async def test_page_loads_fails_without_a_document(page: Page) -> None:
    result = await page_loads(page, {})

    assert not result.passed


@pytest.mark.parametrize(
    ("head", "passed"),
    [
        (VIEWPORT, True),
        ('<META NAME="Viewport" CONTENT="width=1024">', True),
        ("", False),
        ('<meta name="viewport" content="">', False),
        ('<meta name="viewport" content="initial-scale=1">', False),
    ],
)
async def test_has_viewport_meta(page: Page, head: str, passed: bool) -> None:
    await page.set_content(f"<html><head>{head}</head><body>x</body></html>")

    assert (await has_viewport_meta(page, {})).passed is passed


@pytest.mark.parametrize(
    ("text", "passed"),
    [
        ("sunrise bakery", True),
        ("  SUNRISE   Bakery ", True),
        ("open daily", True),
        ("pricing table", False),
        ("secret coupon", False),
    ],
)
async def test_page_has_text(page: Page, text: str, passed: bool) -> None:
    await page.set_content(
        "<body><h1>Welcome to Sunrise\n   Bakery</h1><p>Open <b>daily</b></p>"
        '<p style="display:none">secret coupon</p></body>'
    )

    assert (await page_has_text(page, {"text": text})).passed is passed


@pytest.mark.parametrize("args", [{}, {"text": ""}, {"text": "   "}, {"text": "x" * 501}])
async def test_page_has_text_rejects_bad_arguments(page: Page, args: dict[str, str]) -> None:
    await page.set_content("<body>anything</body>")

    result = await page_has_text(page, args)

    assert not result.passed
    assert "invalid argument" in result.evidence


@pytest.mark.parametrize(
    ("selector", "passed"),
    [("#booking", True), ("form button[type=submit]", True), ("#gallery", False)],
)
async def test_element_exists(page: Page, selector: str, passed: bool) -> None:
    await page.set_content(
        '<body><section id="booking"><form><button type="submit">Go</button></form></section>'
        "</body>"
    )

    assert (await element_exists(page, {"selector": selector})).passed is passed


@pytest.mark.parametrize(
    "args", [{}, {"selector": ""}, {"selector": "#" + "a" * 200}, {"selector": "##broken"}]
)
async def test_element_exists_rejects_bad_selectors(page: Page, args: dict[str, str]) -> None:
    await page.set_content("<body><div id='a'></div></body>")

    result = await element_exists(page, args)

    assert not result.passed


FORM_WITH_SCRIPT = """
<body>
  <form id="contact">
    <input name="name"><input name="email" type="email">
    <select name="plan">
      <option value="basic">Basic</option><option value="pro">Pro</option>
    </select>
    <input name="agree" type="checkbox">
    <button type="submit">Send</button>
  </form>
  <p id="out"></p>
  <script>
    document.getElementById('contact').addEventListener('submit', (event) => {
      event.preventDefault();
      const form = event.target;
      if (form.plan.value === 'pro' && form.agree.checked) {
        document.getElementById('out').textContent = 'Thanks, ' + form.name.value + '!';
      }
    });
  </script>
</body>
"""


async def test_form_submits_fills_fields_and_waits_for_success_text(page: Page) -> None:
    await page.set_content(FORM_WITH_SCRIPT)

    result = await form_submits(
        page,
        {
            "form_selector": "#contact",
            "values": "name=Ada;email=ada@example.com;plan=pro;agree=on",
            "success_text": "thanks, ada",
        },
    )

    assert result.passed, result.evidence


async def test_form_submits_follows_a_server_round_trip(page: Page) -> None:
    posted: list[str] = []

    async def handle(route: Route) -> None:
        if route.request.method == "POST":
            posted.append(route.request.post_data or "")
            await route.fulfill(content_type="text/html", body="<h1>Message received</h1>")
        else:
            await route.fulfill(
                content_type="text/html",
                body='<form method="post" action="/send"><textarea name="message"></textarea>'
                "<input type=submit value=Send></form>",
            )

    await page.route(f"{FIXTURE_URL}**", handle)
    await page.goto(FIXTURE_URL)

    result = await form_submits(
        page,
        {"form_selector": "form", "values": "message=Hello there", "success_text": "received"},
    )

    assert result.passed, result.evidence
    assert posted == ["message=Hello+there"]


async def test_form_submits_fails_when_success_text_never_appears(page: Page) -> None:
    await page.set_content(FORM_WITH_SCRIPT)

    result = await form_submits(
        page,
        {"form_selector": "#contact", "values": "name=Ada", "success_text": "thanks"},
    )

    assert not result.passed


@pytest.mark.parametrize(
    ("args", "evidence"),
    [
        ({"form_selector": "#contact", "values": "name", "success_text": "x"}, "values"),
        ({"form_selector": "#contact", "values": "=Ada", "success_text": "x"}, "values"),
        ({"form_selector": "#contact", "values": "name=Ada"}, "success_text"),
        ({"values": "name=Ada", "success_text": "x"}, "form_selector"),
        ({"form_selector": "#missing", "values": "name=Ada", "success_text": "x"}, "form"),
        ({"form_selector": "#contact", "values": "phone=1", "success_text": "x"}, "phone"),
    ],
)
async def test_form_submits_reports_bad_arguments_as_failures(
    page: Page, args: dict[str, str], evidence: str
) -> None:
    await page.set_content(FORM_WITH_SCRIPT)

    result = await form_submits(page, args)

    assert not result.passed
    assert evidence in result.evidence


@pytest.mark.parametrize("name", list(SCENARIOS))
async def test_scenarios_never_raise_on_a_closed_page(browser: Browser, name: str) -> None:
    context = await browser.new_context()
    closed = await context.new_page()
    await context.close()

    result = await SCENARIOS[name](
        closed, {"text": "x", "selector": "#a", "form_selector": "form", "success_text": "x"}
    )

    assert not result.passed
    assert len(result.evidence) <= EVIDENCE_LIMIT


BIG_PAGE = """
<body><script>
  const filler = "lorem ipsum ".repeat(400_000);
  document.body.append("early marker " + filler + " late marker");
</script></body>
"""


async def test_page_has_text_only_reads_the_first_200_000_characters(page: Page) -> None:
    await page.set_content(BIG_PAGE)
    assert MAX_PAGE_TEXT_CHARS == 200_000
    started = time.monotonic()

    early = await page_has_text(page, {"text": "EARLY marker"})
    late = await page_has_text(page, {"text": "late marker"})

    assert early.passed
    assert not late.passed
    assert time.monotonic() - started < 3
    assert len(early.evidence) <= EVIDENCE_LIMIT and len(late.evidence) <= EVIDENCE_LIMIT


async def test_has_viewport_meta_reads_a_bounded_attribute(page: Page) -> None:
    padding = "x" * (MAX_ATTRIBUTE_CHARS + 10)
    await page.set_content(
        f'<html><head><meta name="viewport" content="{padding}, width=device-width">'
        "</head><body>x</body></html>"
    )

    result = await has_viewport_meta(page, {})

    assert not result.passed
    assert len(result.evidence) <= EVIDENCE_LIMIT


async def test_form_field_kind_is_read_with_a_bounded_type_attribute(page: Page) -> None:
    await page.set_content(
        f'<form id="f"><input name="q" type="{"t" * 100_000}"><button>Go</button></form>'
        "<script>document.getElementById('f').addEventListener('submit', (event) => {"
        "event.preventDefault(); document.body.append('sent ' + event.target.q.value); });"
        "</script>"
    )

    result = await form_submits(
        page, {"form_selector": "#f", "values": "q=hello", "success_text": "sent hello"}
    )

    assert result.passed, result.evidence
