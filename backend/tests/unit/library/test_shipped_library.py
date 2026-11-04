from __future__ import annotations

import re
from collections import Counter
from collections.abc import AsyncIterator

import pytest
from playwright.async_api import Browser, Page, async_playwright
from playwright.async_api import Error as PlaywrightError
from src.cli.library_sync import DEFAULT_PATH
from src.modules.delivery.scenarios import SCENARIOS
from src.modules.feed.service import DESCRIPTION_MAX_CHARS, FIRST_SENTENCE
from src.modules.library.loader import LibraryLoader
from src.modules.library.models import Difficulty, Persona
from src.modules.library.schemas import ChecklistItem, ChecklistKind, LibraryOrderCreate
from src.modules.orders.brief_renderer import BriefRenderer
from src.modules.review.stack_check import FAMILIES, declared_in_library

# Argument names each scenario reads; scenarios ignore unknown keys, so a typo would pass silently.
SCENARIO_ARGUMENTS: dict[str, frozenset[str]] = {
    "page_loads": frozenset(),
    "has_viewport_meta": frozenset(),
    "no_horizontal_scroll": frozenset(),
    "page_has_text": frozenset({"text"}),
    "element_exists": frozenset({"selector"}),
    "click_changes_text": frozenset({"selector", "text", "state"}),
    "form_submits": frozenset({"form_selector", "values", "success_text"}),
}
SELECTOR_ARGUMENTS = ("selector", "form_selector")
EXPECTED_TEXT_ARGUMENTS = ("text", "success_text")
TEXT_SELECTOR_LITERAL = re.compile(
    r""":(?:has-text|text-is|text)\(\s*(?:"([^"]*)"|'([^']*)')\s*\)"""
)
# Expected texts the brief implies rather than quotes, each with the brief passage it follows from.
DERIVED_TEXTS = {
    ("cleaning-price-calculator", "$95"): "2 bedrooms, 1 bathroom, no extras and one-off",
    ("candle-shop-catalog-react", "Cart (1)"): '"Cart (N)"',
}
LINK_SCHEMES = ('"tel:"', '"mailto:"')
# Every auto check for a tap-to-call or tap-to-email link, with the brief passage that asks for it.
LINK_REQUESTS = {
    ("coffee-shop-landing", "tap-to-call"): "tap to call us",
    ("cleaning-price-calculator", "tap-to-call"): "so people can call us straight away",
    ("yoga-studio-faq", "email-link"): "tap it to write to us",
}
PLAIN_WEB_STACKS = ["html", "css", "javascript"]
LEAKY_WORDS = ("checklist", "gotcha", "scenario", "selector", "hidden", "auto check")
# Sane bounds per difficulty: (min budget cents, max budget cents, min days, max days).
BOUNDS = {
    Difficulty.EASY: (5_000, 40_000, 1, 5),
    Difficulty.MEDIUM: (15_000, 100_000, 2, 7),
}


def shipped() -> list[LibraryOrderCreate]:
    return LibraryLoader().load_dir(DEFAULT_PATH)


def auto_items(entry: LibraryOrderCreate) -> list[ChecklistItem]:
    return [item for item in entry.checklist if item.kind is ChecklistKind.AUTO]


def longest_render(template: str, entry: LibraryOrderCreate) -> str:
    return template.format(
        **{key: max(options, key=len) for key, options in entry.placeholders.items()}
    )


def test_every_shipped_entry_validates() -> None:
    assert shipped()


def test_shipped_library_has_five_easy_and_three_medium_orders() -> None:
    counts = Counter(entry.difficulty for entry in shipped())

    assert counts == {Difficulty.EASY: 5, Difficulty.MEDIUM: 3}


def test_every_persona_is_covered() -> None:
    assert {entry.persona for entry in shipped()} == set(Persona)


def test_file_names_match_slugs() -> None:
    files = sorted(path.stem for path in DEFAULT_PATH.glob("*.yaml"))

    assert files == sorted(entry.slug for entry in shipped())


def test_every_entry_has_at_least_two_gotchas() -> None:
    assert all(len(entry.gotchas) >= 2 for entry in shipped())


def test_every_entry_mixes_auto_and_ai_items() -> None:
    for entry in shipped():
        kinds = {item.kind for item in entry.checklist}
        assert kinds == {ChecklistKind.AUTO, ChecklistKind.AI}, entry.slug


def test_budgets_and_deadlines_are_sane() -> None:
    for entry in shipped():
        low, high, shortest, longest = BOUNDS[entry.difficulty]
        assert low <= entry.budget_min_cents < entry.budget_max_cents <= high, entry.slug
        assert entry.budget_max_cents <= 3 * entry.budget_min_cents, entry.slug
        assert shortest <= entry.deadline_days <= longest, entry.slug


def test_stacks_follow_the_front_end_family() -> None:
    for entry in shipped():
        if entry.difficulty is Difficulty.EASY:
            assert entry.stacks == PLAIN_WEB_STACKS, entry.slug
        else:
            # The whole family, so the feed also shows the order to Nuxt and Next developers.
            assert frozenset(entry.stacks) in FAMILIES, entry.slug
            # Declaring plain HTML/CSS/JS must not satisfy a framework order's stack check.
            assert not declared_in_library(PLAIN_WEB_STACKS, entry.stacks), entry.slug


def test_scenario_argument_table_covers_every_registered_scenario() -> None:
    assert set(SCENARIO_ARGUMENTS) == set(SCENARIOS)


def test_every_auto_item_names_a_registered_scenario_and_known_arguments() -> None:
    for entry in shipped():
        for item in auto_items(entry):
            assert item.scenario in SCENARIOS, f"{entry.slug}/{item.id}"
            unknown = set(item.args) - SCENARIO_ARGUMENTS[item.scenario]
            assert not unknown, f"{entry.slug}/{item.id}: unknown arguments {unknown}"


@pytest.fixture(scope="module")
async def browser() -> AsyncIterator[Browser]:
    async with async_playwright() as playwright:
        launched = await playwright.chromium.launch(headless=True)
        yield launched
        await launched.close()


@pytest.fixture
async def blank_page(browser: Browser) -> AsyncIterator[Page]:
    context = await browser.new_context()
    page = await context.new_page()
    page.set_default_timeout(1000)
    yield page
    await context.close()


async def test_every_auto_item_references_a_registered_scenario(browser: Browser) -> None:
    # A closed page makes every scenario stop right after it validates its arguments.
    context = await browser.new_context()
    closed = await context.new_page()
    await context.close()
    problems: list[str] = []
    for entry in shipped():
        for item in auto_items(entry):
            scenario = SCENARIOS.get(item.scenario or "")
            if scenario is None:
                problems.append(f"{entry.slug}/{item.id}: unknown scenario {item.scenario}")
                continue
            result = await scenario(closed, dict(item.args))
            if result.evidence.startswith("invalid argument"):
                problems.append(f"{entry.slug}/{item.id}: {result.evidence}")

    assert problems == []


async def test_every_selector_argument_parses(blank_page: Page) -> None:
    problems: list[str] = []
    for entry in shipped():
        for item in auto_items(entry):
            for name in SELECTOR_ARGUMENTS:
                if name not in item.args:
                    continue
                try:
                    await blank_page.locator(item.args[name]).count()
                except PlaywrightError as error:
                    problems.append(f"{entry.slug}/{item.id}: {str(error).splitlines()[0]}")

    assert problems == []


def test_feed_description_is_the_whole_first_sentence() -> None:
    for entry in shipped():
        brief = longest_render(entry.brief_template, entry).strip()
        match = FIRST_SENTENCE.match(brief)
        assert match is not None, entry.slug
        assert len(match.group(1)) <= DESCRIPTION_MAX_CHARS, entry.slug


def test_briefs_do_not_leak_hidden_details() -> None:
    for entry in shipped():
        visible = " ".join(
            [
                longest_render(entry.title_template, entry),
                longest_render(entry.brief_template, entry),
            ]
        ).lower()
        assert not [word for word in LEAKY_WORDS if word in visible], entry.slug
        assert not [g for g in entry.gotchas if g.lower() in visible], entry.slug
        assert not [i.id for i in entry.checklist if i.description.lower() in visible], entry.slug


def test_gotchas_do_not_reveal_the_checklist() -> None:
    # Gotchas go into the client's chat prompt, which must never carry the acceptance criteria.
    for entry in shipped():
        secrets = {item.id for item in entry.checklist} | {
            value
            for item in auto_items(entry)
            for name, value in item.args.items()
            if name in EXPECTED_TEXT_ARGUMENTS
        }
        for gotcha in entry.gotchas:
            lowered = gotcha.lower()
            assert not [word for word in LEAKY_WORDS if word in lowered], entry.slug
            assert not [s for s in secrets if s.lower() in lowered], entry.slug


def normalized(text: str) -> str:
    return " ".join(text.split()).lower()


def sample_briefs(entry: LibraryOrderCreate) -> list[str]:
    """The brief through the production renderer once per placeholder option, normalized."""
    renderer = BriefRenderer()
    placeholders = entry.placeholders
    widest = max((len(options) for options in placeholders.values()), default=1)
    return [
        normalized(
            renderer.render(
                entry.brief_template,
                {key: [options[index % len(options)]] for key, options in placeholders.items()},
                "sample",
            )
        )
        for index in range(widest)
    ]


def expected_texts(item: ChecklistItem) -> list[str]:
    texts = [item.args[name] for name in EXPECTED_TEXT_ARGUMENTS if name in item.args]
    for name in SELECTOR_ARGUMENTS:
        for match in TEXT_SELECTOR_LITERAL.finditer(item.args.get(name, "")):
            texts.append(match.group(1) or match.group(2))
    return texts


def test_expected_texts_come_from_the_brief() -> None:
    # A freelancer can only match a hidden check on wording the brief actually gives them.
    derived_used: set[tuple[str, str]] = set()
    for entry in shipped():
        briefs = sample_briefs(entry)
        for item in auto_items(entry):
            for text in expected_texts(item):
                key = (entry.slug, text)
                if key in DERIVED_TEXTS:
                    derived_used.add(key)
                    passage = normalized(DERIVED_TEXTS[key])
                else:
                    passage = normalized(text)
                assert all(passage in brief for brief in briefs), key

    assert derived_used == set(DERIVED_TEXTS)


def test_link_checks_follow_a_request_in_the_brief() -> None:
    # A plain-text phone number or email meets a brief that never asks for a tappable link.
    checked: set[tuple[str, str]] = set()
    for entry in shipped():
        briefs = sample_briefs(entry)
        for item in auto_items(entry):
            if not any(scheme in item.args.get("selector", "") for scheme in LINK_SCHEMES):
                continue
            key = (entry.slug, item.id)
            checked.add(key)
            assert key in LINK_REQUESTS, key
            assert all(normalized(LINK_REQUESTS[key]) in brief for brief in briefs), key

    assert checked == set(LINK_REQUESTS)


def test_photographer_email_link_is_judged_not_machine_checked() -> None:
    # The brief only says "ideally people can click it": the indecisive client leaves it open.
    [entry] = [entry for entry in shipped() if entry.slug == "photographer-portfolio"]
    selectors = " ".join(item.args.get("selector", "") for item in auto_items(entry))

    assert "mailto:" not in selectors
    assert "ideally people can click it" in sample_briefs(entry)[0]


def filter_page(control: str) -> str:
    # Any click or change on the control hides every dish, like a filter that matches nothing.
    return (
        f"{control}<ul><li>Lamb kofta with rice</li><li>Mushroom risotto</li></ul><script>"
        "const hide = () => { for (const dish of document.querySelectorAll('li')) "
        "dish.hidden = true; };"
        "for (const control of document.querySelectorAll('.filter')) {"
        "control.addEventListener('click', hide); control.addEventListener('change', hide); }"
        "</script>"
    )


@pytest.mark.parametrize(
    ("slug", "item_id", "markup"),
    [
        ("barbershop-booking-page", "phone-keypad", '<form><input type="tel"></form>'),
        ("barbershop-booking-page", "phone-keypad", '<form><input inputmode="tel"></form>'),
        ("barbershop-booking-page", "service-picker", "<form><select></select></form>"),
        (
            "barbershop-booking-page",
            "service-picker",
            '<form><div role="radiogroup"><div role="radio">Skin fade</div></div></form>',
        ),
        (
            "barbershop-booking-page",
            "service-picker",
            '<form><ul role="listbox"><li role="option">Skin fade</li></ul></form>',
        ),
        ("cleaning-price-calculator", "tickable-extras", '<input type="checkbox">'),
        ("cleaning-price-calculator", "tickable-extras", '<div role="checkbox">Oven</div>'),
        ("cleaning-price-calculator", "tickable-extras", '<button role="switch">Fridge</button>'),
        (
            "coffee-shop-landing",
            "map-or-route",
            '<iframe src="https://maps.google.com/x"></iframe>',
        ),
        ("coffee-shop-landing", "map-or-route", '<a href="https://maps.app.goo.gl/x">Route</a>'),
        ("coffee-shop-landing", "map-or-route", '<a href="geo:51.5,-0.12">Open in maps</a>'),
        ("coffee-shop-landing", "map-or-route", '<a href="https://waze.com/ul?ll=1,2">Waze</a>'),
        ("coffee-shop-landing", "map-or-route", '<div class="leaflet-container"></div>'),
        ("coffee-shop-landing", "map-or-route", '<div class="mapboxgl-map"></div>'),
        ("coffee-shop-landing", "map-or-route", '<div class="map"></div>'),
        ("coffee-shop-landing", "map-or-route", '<div id="shop-map"></div>'),
        (
            "restaurant-menu-vue",
            "vegetarian-filter",
            filter_page('<button class="filter">Vegetarian</button>'),
        ),
        (
            "restaurant-menu-vue",
            "vegetarian-filter",
            filter_page('<nav role="tablist"><a role="tab" class="filter">Vegetarian</a></nav>'),
        ),
        (
            "restaurant-menu-vue",
            "vegetarian-filter",
            filter_page('<label><input type="radio" name="f" class="filter"> Vegetarian</label>'),
        ),
        (
            "restaurant-menu-vue",
            "spicy-filter",
            filter_page('<div role="tablist"><div role="tab" class="filter">Spicy</div></div>'),
        ),
        (
            "restaurant-menu-vue",
            "spicy-filter",
            filter_page(
                '<input type="radio" id="spicy" name="f" class="filter" hidden>'
                '<label for="spicy">Spicy</label>'
            ),
        ),
    ],
)
async def test_items_accept_common_equivalent_markup(
    blank_page: Page, slug: str, item_id: str, markup: str
) -> None:
    [entry] = [entry for entry in shipped() if entry.slug == slug]
    [item] = [item for item in entry.checklist if item.id == item_id]
    scenario = SCENARIOS[item.scenario or ""]
    await blank_page.set_content(f"<body>{markup}</body>")

    result = await scenario(blank_page, dict(item.args))

    assert result.passed, result.evidence
