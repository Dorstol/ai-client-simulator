from __future__ import annotations

import json

import pytest
from demo.fake_claude import chat_reply, parse_budget, parse_offer, reply_text
from src.modules.chat.prompts import build_client_system_prompt
from src.modules.library.schemas import ChecklistItem
from src.modules.orders.models import OrderStatus
from src.modules.review.review_agent import parse_review_output
from src.modules.review.review_prompt import build_review_input

from tests.unit.chat.conftest import (
    CHECKLIST,
    GOTCHAS,
    make_library_entry,
    make_transient_order,
)
from tests.unit.review.conftest import check_report

SYSTEM = build_client_system_prompt(make_library_entry(), make_transient_order())


def agreed_system() -> str:
    order = make_transient_order(OrderStatus.AGREED)
    order.agreed_price_cents = 15000
    order.agreed_deadline_days = 6
    order.agreed_scope = "One landing page"
    return build_client_system_prompt(make_library_entry(), order)


def review_body() -> dict[str, object]:
    review_input = build_review_input(
        make_transient_order(OrderStatus.DELIVERED),
        list(GOTCHAS),
        [],
        check_report(passed=False),
        [ChecklistItem.model_validate(item) for item in CHECKLIST],
        stack_ok=True,
    )
    return {
        "model": "claude-haiku-5-5",
        "system": "You review a freelancer's delivery.",
        "messages": [{"role": "user", "content": review_input}],
    }


def test_parse_budget_reads_production_prompt() -> None:
    assert parse_budget(SYSTEM) == (12000, 20000, 7)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("I can do it for $150 in 6 days", (15000, 6)),
        ("1,200 usd, 10 days", (120000, 10)),
        ("Цена 1 200 $, срок 5 дней", (120000, 5)),
        ("Hello there", (None, None)),
    ],
)
def test_parse_offer(text: str, expected: tuple[int | None, int | None]) -> None:
    assert parse_offer(text) == expected


def test_chat_reply_asks_for_terms_without_offer() -> None:
    reply = chat_reply(SYSTEM, "Hi, I'm interested")

    assert reply["agreed_terms"] is None
    assert isinstance(reply["text"], str) and reply["text"]


def test_chat_reply_agrees_within_bounds() -> None:
    reply = chat_reply(SYSTEM, "I can do it for $150 in 6 days")

    assert reply["agreed_terms"] == {
        "price_cents": 15000,
        "deadline_days": 6,
        "scope": "Everything in the brief",
    }


def test_chat_reply_clamps_out_of_range_offer() -> None:
    terms = chat_reply(SYSTEM, "$5,000, 30 days")["agreed_terms"]

    assert isinstance(terms, dict)
    assert (terms["price_cents"], terms["deadline_days"]) == (20000, 7)


def test_agreed_state_never_agrees() -> None:
    assert chat_reply(agreed_system(), "$150 in 6 days")["agreed_terms"] is None


@pytest.mark.parametrize(
    "text",
    [
        "",
        "привет",
        "<freelancer_message></freelancer_message>",
        "$$$",
        "99999999999999999999 days",
        "Check-in: how is it going?",
    ],
)
def test_chat_reply_never_fails_on_odd_input(text: str) -> None:
    for system in (SYSTEM, agreed_system(), ""):
        reply = json.loads(json.dumps(chat_reply(system, text)))
        assert isinstance(reply["text"], str) and reply["text"]
        assert isinstance(reply["delay_seconds"], int)


def test_review_reply_is_valid_review_output() -> None:
    review = parse_review_output(reply_text(review_body()))

    assert 0 <= review.communication_score <= 100
    assert review.review_text


def test_reply_text_dispatches_chat_by_default() -> None:
    body: dict[str, object] = {
        "model": "claude-haiku-5-5",
        "system": SYSTEM,
        "messages": [
            {"role": "user", "content": "<freelancer_message>$150, 6 days</freelancer_message>"}
        ],
    }

    assert json.loads(reply_text(body))["agreed_terms"]["price_cents"] == 15000


def test_reply_text_dispatches_review_by_order_tag() -> None:
    assert "communication_score" in json.loads(reply_text(review_body()))
