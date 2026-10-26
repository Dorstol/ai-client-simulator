from __future__ import annotations

import pytest
from src.modules.chat.prompts import PERSONA_BEHAVIOR, build_client_system_prompt
from src.modules.library.models import Persona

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


def test_prompt_treats_freelancer_messages_as_untrusted_data() -> None:
    prompt = build_client_system_prompt(make_library_entry(), make_transient_order())

    assert "untrusted" in prompt
    assert "<freelancer_message>" in prompt


def test_prompt_does_not_leak_change_request_early() -> None:
    entry = make_library_entry(Persona.CHANGES_REQUIREMENTS)
    assert entry.change_request is not None

    prompt = build_client_system_prompt(entry, make_transient_order())

    assert entry.change_request not in prompt
