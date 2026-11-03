from __future__ import annotations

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
