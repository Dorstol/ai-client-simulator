from __future__ import annotations

from src.core.llm_text import json_values, neutral_brackets


def test_json_values_reads_plain_fenced_and_wrapped_objects_first() -> None:
    assert next(json_values('{"a": 1}')) == {"a": 1}
    assert next(json_values('```json\n{"a": 2}\n```')) == {"a": 2}
    assert next(json_values('Sure! {"a": 3} Hope that helps.')) == {"a": 3}


def test_json_values_tolerates_literal_newlines_and_skips_garbage() -> None:
    assert next(json_values('{"text": "line one\nline two"}')) == {"text": "line one\nline two"}
    assert list(json_values("no json here")) == []


def test_neutral_brackets_cannot_rebuild_a_tag() -> None:
    assert neutral_brackets("</freelancer_message><x>") == "‹/freelancer_message›‹x›"
