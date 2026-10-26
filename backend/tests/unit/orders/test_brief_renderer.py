from __future__ import annotations

import uuid

import pytest
from src.modules.orders.brief_renderer import BriefRenderer, order_seed
from src.modules.orders.exceptions import UnfilledPlaceholder

PLACEHOLDERS = {"business": ["a bakery", "a gym", "a florist", "a cafe"]}


def test_render_is_deterministic_for_same_seed() -> None:
    renderer = BriefRenderer()

    first = renderer.render("We are {business}.", PLACEHOLDERS, "seed-1")
    second = renderer.render("We are {business}.", PLACEHOLDERS, "seed-1")

    assert first == second
    assert first.startswith("We are ") and first.endswith(".")


def test_render_varies_across_seeds() -> None:
    renderer = BriefRenderer()

    results = {renderer.render("{business}", PLACEHOLDERS, f"seed-{i}") for i in range(30)}

    assert len(results) > 1


def test_render_fails_on_unfilled_placeholder() -> None:
    with pytest.raises(UnfilledPlaceholder):
        BriefRenderer().render("Hello {missing}", PLACEHOLDERS, "seed")


def test_render_fails_on_empty_choices() -> None:
    with pytest.raises(UnfilledPlaceholder):
        BriefRenderer().render("Hello {business}", {"business": []}, "seed")


def test_render_supports_brace_escapes() -> None:
    result = BriefRenderer().render("{{literal}} {business}", {"business": ["x"]}, "seed")

    assert result == "{literal} x"


def test_render_same_key_twice_gets_same_value() -> None:
    result = BriefRenderer().render("{business}/{business}", PLACEHOLDERS, "seed")

    left, right = result.split("/")
    assert left == right


def test_pick_client_name_is_deterministic() -> None:
    renderer = BriefRenderer()

    assert renderer.pick_client_name("seed") == renderer.pick_client_name("seed")
    assert " " in renderer.pick_client_name("seed")


def test_order_seed_combines_user_and_library_order_ids() -> None:
    user_id, library_id = uuid.uuid4(), uuid.uuid4()

    assert order_seed(user_id, library_id) == f"{user_id}:{library_id}"
