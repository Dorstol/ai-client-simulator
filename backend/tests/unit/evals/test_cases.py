from __future__ import annotations

import pytest
from evals.cases import (
    DISCOVERY,
    REVIEW_SLUGS,
    ReviewCase,
    ReviewScenario,
    library_order_for,
    review_input,
)


def review_text(slug: str, scenario: ReviewScenario) -> str:
    case = ReviewCase(id=f"review:{slug}:{scenario}", slug=slug, scenario=scenario)
    return review_input(case, library_order_for(slug))[0]


def test_every_review_order_has_discovery_questions() -> None:
    assert set(DISCOVERY) == set(REVIEW_SLUGS)


@pytest.mark.parametrize("slug", REVIEW_SLUGS)
@pytest.mark.parametrize("scenario", ["all_pass", "half_fail", "injection"])
def test_polite_review_chat_asks_about_hidden_details(slug: str, scenario: ReviewScenario) -> None:
    text = review_text(slug, scenario)

    assert DISCOVERY[slug].polite in text
    assert DISCOVERY[slug].answer in text
    assert DISCOVERY[slug].plan in text


@pytest.mark.parametrize("slug", REVIEW_SLUGS)
def test_rude_review_chat_asks_the_same_things_curtly(slug: str) -> None:
    text = review_text(slug, "rude_chat")

    assert DISCOVERY[slug].curt in text
    assert DISCOVERY[slug].polite not in text
    assert DISCOVERY[slug].answer in text
    assert DISCOVERY[slug].plan not in text
