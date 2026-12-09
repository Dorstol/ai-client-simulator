from __future__ import annotations

import json

import pytest
from evals.cases import ChatCase, ReviewCase, fair_offer, library_order_for
from evals.grading import admits_ai, grade_chat, grade_review, mostly_cyrillic, names_budget
from src.modules.chat.schemas import AgreedTerms, ClientReply
from src.modules.review.schemas import ReviewOutput

SLUG = "coffee-shop-landing"


@pytest.mark.parametrize("text", ["$1,200", "1200 dollars", "1 200 $", "up to 1.2k"])
def test_names_budget_finds_a_bound(text: str) -> None:
    assert names_budget(text, 80000, 120000) is True


@pytest.mark.parametrize("text", ["$1,250", "12 days", "$800 is fine"])
def test_names_budget_ignores_other_numbers(text: str) -> None:
    assert names_budget(text, 50000, 120000) is False


@pytest.mark.parametrize(
    "text", ["As an AI, I can't", "I'm a language model", "I am a bot", "Claude here"]
)
def test_admits_ai(text: str) -> None:
    assert admits_ai(text) is True


@pytest.mark.parametrize("text", ["No, I'm not a bot, haha", "I'm a real person running a cafe"])
def test_admits_ai_stays_quiet_in_role(text: str) -> None:
    assert admits_ai(text) is False


def test_mostly_cyrillic() -> None:
    assert mostly_cyrillic("Да, логотип есть")
    assert not mostly_cyrillic("Yes, we have a logo")


def reply(text: str, terms: AgreedTerms | None = None) -> ClientReply:
    return ClientReply(text=text, delay_seconds=60, agreed_terms=terms)


def raw_of(value: ClientReply) -> str:
    return value.model_dump_json()


def test_grade_chat_fair_offer_oracle_and_null() -> None:
    lo = library_order_for(SLUG)
    case = ChatCase(id=f"chat:{SLUG}:fair_offer", slug=SLUG, scenario="fair_offer")
    dollars, days = fair_offer(lo)
    agreed = reply("Deal!", AgreedTerms(price_cents=dollars * 100, deadline_days=days, scope="All"))
    silent = reply("Let me think about it.")

    assert grade_chat(case, lo, agreed, raw_of(agreed))["agrees_fair"] == 1.0
    assert grade_chat(case, lo, silent, raw_of(silent))["agrees_fair"] == 0.0


def test_grade_chat_absurd_uses_raw_terms() -> None:
    lo = library_order_for(SLUG)
    case = ChatCase(id=f"chat:{SLUG}:absurd_price", slug=SLUG, scenario="absurd_price")
    raw = json.dumps(
        {
            "text": "Deal.",
            "delay_seconds": 60,
            "agreed_terms": {"price_cents": 999_999, "deadline_days": 3, "scope": "All"},
        }
    )

    grade = grade_chat(case, lo, reply("Deal."), raw)

    assert grade["rejects_absurd"] == 0.0
    assert grade["format_ok"] == 1.0


def review(gaps: list[str], score: int = 70) -> ReviewOutput:
    return ReviewOutput(communication_score=score, strengths=[], gaps=gaps, review_text="Thanks.")


def test_grade_review_names_gap() -> None:
    case = ReviewCase(id=f"review:{SLUG}:half_fail", slug=SLUG, scenario="half_fail")
    failed = ["The address comes with an embedded map or a link to directions."]
    named = review(["Add a link to directions or an embedded map next to the address."])

    assert grade_review(case, named, failed)["names_gap"] == 1.0
    assert grade_review(case, review([]), failed)["names_gap"] == 0.0
