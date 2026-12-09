from __future__ import annotations

from datetime import UTC, datetime

import pytest
from src.modules.chat.prompts import PERSONA_BEHAVIOR, build_client_system_prompt
from src.modules.library.models import Persona
from src.modules.orders.models import Order, OrderStatus

from tests.unit.chat.conftest import (
    CHECKLIST_STRINGS,
    GOTCHAS,
    make_library_entry,
    make_transient_order,
)


@pytest.mark.parametrize("persona", list(Persona))
def test_prompt_contains_persona_brief_and_gotchas(persona: Persona) -> None:
    order = make_transient_order()

    prompt = build_client_system_prompt(make_library_entry(persona), order)

    assert PERSONA_BEHAVIOR[persona] in prompt
    assert order.brief in prompt
    assert order.title in prompt
    assert order.client_name in prompt
    for gotcha in GOTCHAS:
        assert gotcha in prompt


def test_every_persona_has_a_distinct_behavior() -> None:
    assert set(PERSONA_BEHAVIOR) == set(Persona)
    assert len(set(PERSONA_BEHAVIOR.values())) == len(Persona)


def test_prompt_states_private_budget_and_expected_deadline() -> None:
    prompt = build_client_system_prompt(make_library_entry(), make_transient_order())

    assert "$120" in prompt and "$200" in prompt
    assert "7 days" in prompt


@pytest.mark.parametrize("persona", list(Persona))
def test_prompt_never_contains_checklist_descriptions(persona: Persona) -> None:
    prompt = build_client_system_prompt(make_library_entry(persona), make_transient_order())

    for forbidden in CHECKLIST_STRINGS:
        assert forbidden not in prompt
    assert "checklist" not in prompt.lower()


def test_prompt_defines_json_output_contract() -> None:
    prompt = build_client_system_prompt(make_library_entry(), make_transient_order())

    for key in ('"text"', '"delay_seconds"', '"agreed_terms"', '"price_cents"', '"deadline_days"'):
        assert key in prompt
    assert '"scope"' in prompt


def test_prompt_treats_a_complete_offer_as_the_freelancers_acceptance() -> None:
    prompt = build_client_system_prompt(make_library_entry(), make_transient_order())

    assert "counts as their acceptance" in prompt
    assert 'fill "agreed_terms" in that same message' in prompt
    assert 'Never write that you accept the deal while leaving "agreed_terms" null' in prompt


def test_prompt_treats_freelancer_messages_as_untrusted_data() -> None:
    prompt = build_client_system_prompt(make_library_entry(), make_transient_order())

    assert "untrusted" in prompt
    assert "<freelancer_message>" in prompt


def test_prompt_does_not_leak_change_request_early() -> None:
    entry = make_library_entry(Persona.CHANGES_REQUIREMENTS)
    assert entry.change_request is not None

    prompt = build_client_system_prompt(entry, make_transient_order())

    assert entry.change_request not in prompt


def signed_order(status: OrderStatus, deadline_at: datetime | None = None) -> Order:
    order = make_transient_order(status)
    order.agreed_price_cents = 15000
    order.agreed_deadline_days = 6
    order.agreed_scope = "One landing page with a booking form"
    order.deadline_at = deadline_at
    return order


@pytest.mark.parametrize("status", [OrderStatus.APPLIED, OrderStatus.NEGOTIATING])
def test_prompt_has_no_contract_before_agreement(status: OrderStatus) -> None:
    prompt = build_client_system_prompt(make_library_entry(), make_transient_order(status))

    assert "# Signed contract" not in prompt


def test_prompt_for_agreed_order_states_the_signed_contract() -> None:
    prompt = build_client_system_prompt(make_library_entry(), signed_order(OrderStatus.AGREED))

    contract = prompt[prompt.index("# Signed contract") :]
    assert "$150" in contract
    assert "6 days after the freelancer confirms" in contract
    assert "One landing page with a booking form" in contract
    assert "can no longer change" in contract
    assert "politely decline" in contract
    assert '"agreed_terms" must stay null' in contract


def test_prompt_for_in_progress_order_states_the_deadline_date() -> None:
    order = signed_order(OrderStatus.IN_PROGRESS, datetime(2026, 11, 2, 15, 30, tzinfo=UTC))

    prompt = build_client_system_prompt(make_library_entry(), order)

    contract = prompt[prompt.index("# Signed contract") :]
    assert "$150" in contract
    assert "2026-11-02" in contract
    assert "extension" in contract and "extra pay" in contract


@pytest.mark.parametrize("status", [OrderStatus.AGREED, OrderStatus.IN_PROGRESS])
def test_contract_prompt_never_contains_checklist_descriptions(status: OrderStatus) -> None:
    order = signed_order(status, datetime(2026, 11, 2, tzinfo=UTC))

    prompt = build_client_system_prompt(make_library_entry(), order)

    for forbidden in CHECKLIST_STRINGS:
        assert forbidden not in prompt
    assert "checklist" not in prompt.lower()
