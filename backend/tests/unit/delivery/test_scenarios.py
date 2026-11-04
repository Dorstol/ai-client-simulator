from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator

import pytest
from playwright.async_api import Browser, Page, Route, async_playwright
from src.modules.delivery import scenarios
from src.modules.delivery.checker_protocol import STEP_SECONDS
from src.modules.delivery.scenarios import (
    MAX_ATTRIBUTE_CHARS,
    MAX_PAGE_TEXT_CHARS,
    MOBILE_VIEWPORT,
    REVEAL_TIMEOUT_SECONDS,
    SCENARIOS,
    SHOWN_CHECK_MS,
    Scenario,
    click_changes_text,
    element_exists,
    form_submits,
    has_viewport_meta,
    no_horizontal_scroll,
    page_has_text,
    page_loads,
)
from src.modules.delivery.schemas import EVIDENCE_LIMIT, CheckResult

from tests.unit.delivery.conftest import RSS_GROWTH_LIMIT_BYTES, peak_rss_bytes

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


@pytest.fixture
def quick_reveal(monkeypatch: pytest.MonkeyPatch) -> None:
    # Failing paths wait out the whole reveal timeout; keep them short in tests.
    monkeypatch.setattr(scenarios, "REVEAL_TIMEOUT_SECONDS", 0.6)


async def serve(page: Page, status: int, body: str) -> None:
    async def fulfill(route: Route) -> None:
        await route.fulfill(status=status, content_type="text/html", body=body)

    await page.route(f"{FIXTURE_URL}**", fulfill)


def test_scenario_registry_has_exactly_the_known_set() -> None:
    assert set(SCENARIOS) == {
        "page_loads",
        "has_viewport_meta",
        "page_has_text",
        "element_exists",
        "form_submits",
        "no_horizontal_scroll",
        "click_changes_text",
    }


def test_check_result_truncates_evidence() -> None:
    result = CheckResult(id="x", passed=True, evidence="e" * 1000)

    assert len(result.evidence) == EVIDENCE_LIMIT == 300


def test_check_result_removes_nul_from_page_evidence() -> None:
    # Evidence is page text and is stored in JSONB, which cannot hold NUL.
    result = CheckResult(id="x", passed=False, evidence="found\x00 text")

    assert result.evidence == "found text"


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
        ({"form_selector": "#contact", "values": "plan=enterprise", "success_text": "x"}, "plan"),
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
    # The 30 MB attribute is built in the page, so only what the scenario reads can reach us.
    await page.set_content(
        '<form id="f"><input name="q"><button>Go</button></form><script>'
        "const form = document.getElementById('f');"
        "form.q.setAttribute('type', 't'.repeat(30_000_000));"
        "form.addEventListener('submit', (event) => {"
        "event.preventDefault(); document.body.append('sent ' + event.target.q.value); });"
        "</script>"
    )
    before = peak_rss_bytes()

    result = await form_submits(
        page, {"form_selector": "#f", "values": "q=hello", "success_text": "sent hello"}
    )

    assert peak_rss_bytes() - before < RSS_GROWTH_LIMIT_BYTES
    assert result.passed, result.evidence


async def test_form_submits_without_a_submit_control_requests_submission(page: Page) -> None:
    await page.set_content(
        '<form id="bare"><input name="q"></form><script>'
        "document.getElementById('bare').addEventListener('submit', (event) => {"
        "event.preventDefault(); document.body.append('sent ' + event.target.q.value); });"
        "</script>"
    )

    result = await form_submits(
        page, {"form_selector": "#bare", "values": "q=hi", "success_text": "sent hi"}
    )

    assert result.passed, result.evidence


@pytest.mark.parametrize(
    ("form_selector", "evidence"),
    [("xpath=//form", "form could not be submitted"), ("div", "not a form")],
)
async def test_form_submits_fallback_needs_a_css_selector_for_a_form(
    page: Page, form_selector: str, evidence: str
) -> None:
    await page.set_content('<div><form><input name="q"></form></div>')

    result = await form_submits(
        page, {"form_selector": form_selector, "values": "", "success_text": "sent"}
    )

    assert not result.passed
    assert evidence in result.evidence


async def test_form_submits_fallback_never_submits_a_different_form(page: Page) -> None:
    # Playwright's first ".f" is inside a shadow root, which querySelectorAll cannot see.
    await page.set_content(
        '<div id="host"></div><form class="f"><input name="q"></form><script>'
        "const shadow = document.getElementById('host').attachShadow({ mode: 'open' });"
        "shadow.innerHTML = '<form class=\"f\"></form>';"
        "document.querySelector('form.f').addEventListener('submit', (event) => {"
        "event.preventDefault(); document.body.append('wrong form'); });"
        "</script>"
    )

    result = await form_submits(
        page, {"form_selector": ".f", "values": "", "success_text": "wrong form"}
    )

    assert not result.passed
    assert "form could not be submitted" in result.evidence


@pytest.mark.parametrize(
    ("scenario", "args"),
    [
        (element_exists, {"selector": "_react=App"}),
        (element_exists, {"selector": "#app >> _vue = list-item"}),
        (form_submits, {"form_selector": "_react=Form", "values": "", "success_text": "x"}),
        (click_changes_text, {"selector": "_vue=faq-item", "text": "x"}),
    ],
)
async def test_selectors_that_run_in_the_page_world_are_rejected(
    page: Page, scenario: Scenario, args: dict[str, str]
) -> None:
    await page.set_content("<div id='app'><form></form></div>")

    result = await scenario(page, args)

    assert not result.passed
    assert "invalid argument" in result.evidence


# Page scripts may replace any built-in of their own JS world. Each page below builds a 30 MB
# value and rigs one built-in so that a scenario script running in that world would return or
# throw it, which Playwright would then parse inside the worker.
HOSTILE_PAGE = """<!doctype html><html><head>
<meta name="viewport" content="width=device-width, initial-scale=1"></head><body>
<h1>Hostile heading</h1>
<form id="typed"><input name="q"><button type="submit">Go</button></form>
<form id="bare"><input type="hidden" name="h" value="1"></form>
<script>
  document.getElementById("typed").addEventListener("submit", (event) => {
    event.preventDefault();
    document.body.append("sent " + event.target.q.value);
  });
  document.getElementById("bare").addEventListener("submit", (event) => {
    event.preventDefault();
    document.body.append("sent bare");
  });
  const big = "x".repeat(30000000);
  TAMPER
</script></body></html>"""

TAMPERS = {
    "string-includes": "String.prototype.includes = function () { return big; };",
    "string-slice": "String.prototype.slice = function () { return big; };",
    "array-slice": "Array.prototype.slice = function () { throw new Error(big); };",
    "get-attribute": (
        "Element.prototype.getAttribute = function () {"
        " const value = { pad: big }; value.slice = () => value;"
        " value.toLowerCase = () => big; return value; };"
    ),
    "request-submit": "HTMLFormElement.prototype.requestSubmit = function () { return big; };",
    "thrown-error": "String.prototype.toLowerCase = function () { throw new Error(big); };",
    "global-eval": "window.eval = function () { return function () { return big; }; };",
}

CALLS: dict[str, tuple[Scenario, dict[str, str]]] = {
    "page_has_text": (page_has_text, {"text": "hostile heading"}),
    "has_viewport_meta": (has_viewport_meta, {}),
    "form_field_kind": (
        form_submits,
        {"form_selector": "#typed", "values": "q=hello", "success_text": "sent hello"},
    ),
    "form_request_submit": (
        form_submits,
        {"form_selector": "#bare", "values": "", "success_text": "sent bare"},
    ),
}


@pytest.mark.parametrize(
    ("tamper", "call"),
    [
        ("string-includes", "page_has_text"),
        ("thrown-error", "page_has_text"),
        ("array-slice", "page_has_text"),
        ("global-eval", "page_has_text"),
        ("string-slice", "has_viewport_meta"),
        ("get-attribute", "has_viewport_meta"),
        ("global-eval", "has_viewport_meta"),
        ("get-attribute", "form_field_kind"),
        ("string-slice", "form_field_kind"),
        ("thrown-error", "form_field_kind"),
        ("request-submit", "form_request_submit"),
        ("array-slice", "form_request_submit"),
        ("global-eval", "form_request_submit"),
    ],
)
async def test_tampered_page_builtins_cannot_push_data_into_the_worker(
    page: Page, tamper: str, call: str
) -> None:
    scenario, args = CALLS[call]
    await page.set_content(HOSTILE_PAGE.replace("TAMPER", TAMPERS[tamper]))
    before = peak_rss_bytes()
    started = time.monotonic()

    result = await scenario(page, args)

    assert time.monotonic() - started < 3
    assert peak_rss_bytes() - before < RSS_GROWTH_LIMIT_BYTES
    assert result.passed, result.evidence


async def test_form_submits_selects_an_option_without_reading_its_value(page: Page) -> None:
    # The option matches by label and carries a 30 MB value that never needs to leave the page.
    await page.set_content(
        '<form id="f"><select name="plan"><option>Basic</option><option id="pro">Pro</option>'
        "</select><button>Go</button></form><script>"
        "document.getElementById('pro').value = 'v'.repeat(30_000_000);"
        "document.getElementById('f').addEventListener('submit', (event) => {"
        "event.preventDefault();"
        "document.body.append('picked ' + event.target.plan.selectedIndex); });"
        "</script>"
    )
    before = peak_rss_bytes()

    result = await form_submits(
        page, {"form_selector": "#f", "values": "plan=Pro", "success_text": "picked 1"}
    )

    assert peak_rss_bytes() - before < RSS_GROWTH_LIMIT_BYTES
    assert result.passed, result.evidence


def phone_page(head: str, body: str) -> str:
    return f"<!doctype html><html><head>{VIEWPORT}{head}</head><body>{body}</body></html>"


@pytest.mark.parametrize(
    ("head", "body", "passed"),
    [
        ("", "<p>Fits any screen</p>", True),
        ("", '<div style="width:1200px">Fixed desktop layout</div>', False),
        (
            "<style>.wide{width:1200px} @media (max-width:600px){.wide{width:auto}}</style>",
            '<div class="wide">Media query</div>',
            True,
        ),
        ("<style>body{overflow-x:hidden}</style>", '<div style="width:1200px">x</div>', False),
        ("<style>html,body{overflow-x:hidden}</style>", '<div style="width:1200px">x</div>', True),
        ("<style>body{margin:0}</style>", '<div style="width:376px">1px over</div>', True),
        ("<style>body{margin:0}</style>", '<div style="width:380px">5px over</div>', False),
    ],
)
async def test_no_horizontal_scroll_measures_the_page_at_phone_width(
    page: Page, head: str, body: str, passed: bool
) -> None:
    await serve(page, 200, phone_page(head, body))
    await page.goto(FIXTURE_URL)

    result = await no_horizontal_scroll(page, {})

    assert result.passed is passed, result.evidence
    assert page.viewport_size == MOBILE_VIEWPORT


async def test_no_horizontal_scroll_reloads_so_scripts_lay_out_for_the_phone(page: Page) -> None:
    # Fits on the 1280px desktop either way; only a fresh load at phone width picks 100%.
    script = (
        '<div id="box">x</div><script>document.getElementById("box").style.width = '
        'window.innerWidth < 600 ? "100%" : "1200px";</script>'
    )
    await serve(page, 200, phone_page("", script))
    await page.goto(FIXTURE_URL)

    result = await no_horizontal_scroll(page, {})

    assert result.passed, result.evidence


async def test_no_horizontal_scroll_waits_for_the_network_to_settle(page: Page) -> None:
    # The layout widens only once a late request finishes, after the load event.
    body = phone_page(
        "",
        '<div id="box">x</div><script>fetch("/layout").then(() => {'
        'document.getElementById("box").style.width = "1200px"; });</script>',
    )

    async def handle(route: Route) -> None:
        if route.request.url.endswith("/layout"):
            await asyncio.sleep(0.3)
            await route.fulfill(status=200, content_type="application/json", body="{}")
        else:
            await route.fulfill(status=200, content_type="text/html", body=body)

    await page.route(f"{FIXTURE_URL}**", handle)
    await page.goto(FIXTURE_URL)

    result = await no_horizontal_scroll(page, {})

    assert not result.passed
    assert "scrolls sideways" in result.evidence


async def test_no_horizontal_scroll_needs_a_loaded_page(page: Page) -> None:
    result = await no_horizontal_scroll(page, {})

    assert not result.passed
    assert "no page" in result.evidence


async def test_no_horizontal_scroll_ignores_tampered_page_builtins(page: Page) -> None:
    await serve(
        page,
        200,
        phone_page(
            "",
            "<p>fits</p><script>const big = 'x'.repeat(30000000);"
            "Object.defineProperty(Element.prototype, 'scrollWidth', "
            "{ get() { throw new Error(big); } });"
            "Object.defineProperty(Document.prototype, 'scrollingElement', "
            "{ get() { return big; } });</script>",
        ),
    )
    await page.goto(FIXTURE_URL)
    before = peak_rss_bytes()

    result = await no_horizontal_scroll(page, {})

    assert peak_rss_bytes() - before < RSS_GROWTH_LIMIT_BYTES
    assert result.passed, result.evidence


# A max-height accordion clips its answer: Playwright alone calls the clipped <p> visible.
ACCORDION = """<!doctype html><html><head><style>
.answer { max-height: 0; overflow: hidden; transition: max-height 0.2s; }
.open .answer { max-height: 300px; }
</style></head><body>
<div class="item"><button class="question">Do I need to bring my own mat?</button>
<div class="answer"><p>No, we have mats, blocks and blankets for everyone.</p></div></div>
<details><summary>Is there parking?</summary><p>Free street parking after 6 pm.</p></details>
SCRIPT
</body></html>"""
ACCORDION_SCRIPT = """<script>
for (const button of document.querySelectorAll(".question")) {
  button.addEventListener("click", () => button.parentElement.classList.toggle("open"));
}
</script>"""

MENU = """<!doctype html><body>
<button type="button" class="filter" hidden>Vegetarian</button>
<button type="button" class="filter">Vegetarian</button>
<ul><li data-veg="no">Lamb kofta</li><li data-veg="yes">Mushroom risotto</li></ul>
SCRIPT
</body>"""
MENU_SCRIPT = """<script>
for (const button of document.querySelectorAll(".filter")) {
  button.addEventListener("click", () => {
    for (const item of document.querySelectorAll("li")) item.hidden = item.dataset.veg === "no";
  });
}
</script>"""


@pytest.mark.parametrize(
    ("selector", "text"),
    [
        (':text("Do I need to bring my own mat")', "we have mats, blocks"),
        (':text("is there parking")', "FREE street parking"),
    ],
)
async def test_click_changes_text_reveals_a_collapsed_answer(
    page: Page, selector: str, text: str
) -> None:
    await page.set_content(ACCORDION.replace("SCRIPT", ACCORDION_SCRIPT))

    result = await click_changes_text(page, {"selector": selector, "text": text})

    assert result.passed, result.evidence


async def test_click_changes_text_fails_when_the_answer_is_shown_before_the_click(
    page: Page,
) -> None:
    await page.set_content(
        "<body><button>Do I need to bring my own mat?</button><p>No, we have mats.</p></body>"
    )

    result = await click_changes_text(page, {"selector": "button", "text": "we have mats"})

    assert not result.passed
    assert "already shown" in result.evidence


async def test_click_changes_text_fails_when_a_clipped_answer_never_opens(
    page: Page, quick_reveal: None
) -> None:
    await page.set_content(ACCORDION.replace("SCRIPT", ""))

    result = await click_changes_text(
        page, {"selector": ".question", "text": "we have mats", "state": "visible"}
    )

    assert not result.passed
    assert "did not appear" in result.evidence


async def test_click_changes_text_hides_text_with_the_first_visible_match(page: Page) -> None:
    await page.set_content(MENU.replace("SCRIPT", MENU_SCRIPT))

    result = await click_changes_text(
        page,
        {"selector": 'button:has-text("Vegetarian")', "text": "lamb kofta", "state": "hidden"},
    )

    assert result.passed, result.evidence
    assert await page.get_by_text("Mushroom risotto").is_visible()


async def test_click_changes_text_fails_when_hidden_text_stays_visible(
    page: Page, quick_reveal: None
) -> None:
    await page.set_content(MENU.replace("SCRIPT", ""))

    result = await click_changes_text(
        page, {"selector": ".filter", "text": "lamb kofta", "state": "hidden"}
    )

    assert not result.passed
    assert "still shown" in result.evidence


async def test_click_changes_text_hidden_needs_the_text_shown_first(page: Page) -> None:
    await page.set_content(MENU.replace("SCRIPT", MENU_SCRIPT))

    result = await click_changes_text(
        page, {"selector": ".filter", "text": "beef stew", "state": "hidden"}
    )

    assert not result.passed
    assert "not shown before" in result.evidence


async def test_click_changes_text_needs_a_visible_element_to_click(page: Page) -> None:
    await page.set_content("<body><button hidden>Open</button><p hidden>Answer</p></body>")

    result = await click_changes_text(page, {"selector": "button", "text": "answer"})

    assert not result.passed
    assert "no visible element" in result.evidence


@pytest.mark.parametrize(
    ("args", "name"),
    [
        ({}, "selector"),
        ({"selector": "button"}, "text"),
        ({"selector": "button", "text": "x" * 501}, "text"),
        ({"selector": "button", "text": "x", "state": "shown"}, "state"),
        ({"selector": "button", "text": "x", "state": "Hidden"}, "state"),
        ({"selector": "button", "text": "x", "state": ""}, "state"),
    ],
)
async def test_click_changes_text_rejects_bad_arguments(
    page: Page, args: dict[str, str], name: str
) -> None:
    await page.set_content("<body><button>Open</button><p hidden>x</p></body>")

    result = await click_changes_text(page, args)

    assert not result.passed
    assert result.evidence == f"invalid argument: {name}"


def test_click_changes_text_waits_fit_inside_one_check_step() -> None:
    # Otherwise the step timeout fires first and hides the scenario's own failure message.
    assert SHOWN_CHECK_MS / 1000 + REVEAL_TIMEOUT_SECONDS < STEP_SECONDS


CART_DRAWER = """<!doctype html><html><head><style>
.backdrop { position: fixed; inset: 0; background: rgba(0, 0, 0, 0.5); z-index: 10; }
.drawer { position: fixed; top: 0; right: 0; width: 300px; height: 100%; z-index: 11; }
</style></head><body>
<header><button id="cart">Cart (0)</button></header>
<div class="card"><h2>Lavender Field</h2><button class="add">Add to cart</button></div>
<script>
let count = 0;
document.querySelector(".add").addEventListener("click", () => {
  count += 1;
  document.getElementById("cart").textContent = "Cart (" + count + ")";
  const backdrop = document.createElement("div");
  backdrop.className = "backdrop";
  const drawer = document.createElement("aside");
  drawer.className = "drawer";
  drawer.textContent = "Your cart";
  document.body.append(backdrop, drawer);
});
</script></body></html>"""


async def test_click_changes_text_counts_text_under_an_overlay_as_shown(page: Page) -> None:
    await page.set_content(CART_DRAWER)

    result = await click_changes_text(
        page, {"selector": 'button:has-text("Add to cart")', "text": "Cart (1)"}
    )

    assert result.passed, result.evidence


async def test_click_changes_text_ignores_pointer_events_on_the_revealed_text(
    page: Page,
) -> None:
    await page.set_content(
        '<body><button id="q">Do I need a mat?</button>'
        '<p id="a" hidden style="pointer-events: none">No, we have mats.</p>'
        "<script>document.getElementById('q').addEventListener('click', () => {"
        "document.getElementById('a').hidden = false; });</script></body>"
    )

    result = await click_changes_text(page, {"selector": "#q", "text": "we have mats"})

    assert result.passed, result.evidence


@pytest.mark.parametrize(
    "hide",
    [
        'item.style.opacity = "0";',
        'item.style.maxHeight = "0"; item.style.overflow = "hidden";',
        'item.style.visibility = "hidden";',
    ],
)
async def test_click_changes_text_treats_faded_or_collapsed_items_as_hidden(
    page: Page, hide: str
) -> None:
    await page.set_content(
        '<body><button type="button" id="veg">Vegetarian</button><ul>'
        '<li data-veg="no"><span>Lamb kofta</span></li>'
        '<li data-veg="yes"><span>Mushroom risotto</span></li></ul><script>'
        "document.getElementById('veg').addEventListener('click', () => {"
        "for (const item of document.querySelectorAll('li[data-veg=no]')) {" + hide + "}"
        "});</script></body>"
    )

    result = await click_changes_text(
        page, {"selector": "#veg", "text": "lamb kofta", "state": "hidden"}
    )

    assert result.passed, result.evidence


async def test_click_changes_text_ignores_text_that_exists_only_in_scripts(
    page: Page, quick_reveal: None
) -> None:
    await page.set_content(
        '<body><button id="q">Open</button><div id="out"></div><script>'
        "const answer = 'we have mats, blocks and blankets';"
        "document.getElementById('q').addEventListener('click', () => {});</script></body>"
    )

    result = await click_changes_text(page, {"selector": "#q", "text": "we have mats"})

    assert not result.passed
    assert result.evidence == "the text did not appear after the click"


async def test_click_changes_text_ignores_tampered_page_builtins(page: Page) -> None:
    await page.set_content(
        '<body><button id="q">Do I need a mat?</button><p id="a" hidden>No, we have mats.</p>'
        "<script>const big = 'x'.repeat(30000000);"
        "document.getElementById('q').addEventListener('click', () => {"
        "document.getElementById('a').hidden = false;"
        "Element.prototype.checkVisibility = () => { throw new Error(big); };"
        "Element.prototype.getBoundingClientRect = () => ({ left: big });"
        "window.getComputedStyle = () => big;"
        "Object.defineProperty(Node.prototype, 'textContent', { get() { return big; } });"
        "String.prototype.includes = () => big;"
        "});</script></body>"
    )
    before = peak_rss_bytes()

    result = await click_changes_text(page, {"selector": "#q", "text": "we have mats"})

    assert peak_rss_bytes() - before < RSS_GROWTH_LIMIT_BYTES
    assert result.passed, result.evidence


@pytest.fixture
def small_text_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scenarios, "MAX_TEXT_SCAN_CHARS", 10_000)


REVEAL_WITH_BUNDLE = (
    '<body><button id="q">Do I need a mat?</button><p id="a" hidden>No, we have mats.</p>'
    "<script>document.getElementById('q').addEventListener('click', () => {"
    "document.getElementById('a').hidden = false; });"
    "const bundle = document.createElement('script');"
    "bundle.textContent = '/*' + 'x'.repeat(20000) + '*/';"
    "document.body.append(bundle);</script></body>"
)


async def test_click_changes_text_does_not_spend_its_text_budget_on_scripts(
    page: Page, small_text_budget: None
) -> None:
    await page.set_content(REVEAL_WITH_BUNDLE)

    result = await click_changes_text(page, {"selector": "#q", "text": "we have mats"})

    assert result.passed, result.evidence


async def test_click_changes_text_gives_up_on_text_beyond_its_budget(
    page: Page, small_text_budget: None
) -> None:
    await page.set_content(
        '<body><button id="q">Filter</button><p>Lamb kofta</p>'
        "<p>" + "filler " * 3000 + "</p></body>"
    )

    result = await click_changes_text(
        page, {"selector": "#q", "text": "lamb kofta", "state": "hidden"}
    )

    assert not result.passed
    assert result.evidence == "could not read the page text"
