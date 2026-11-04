from __future__ import annotations

import json

from src.modules.review.review_agent import parse_review_output


def test_nul_characters_are_removed_from_the_review() -> None:
    raw = json.dumps(
        {
            "communication_score": 70,
            "strengths": ["Clear\x00 updates"],
            "gaps": ["\x00Missed SMS"],
            "review_text": "Good\x00 work",
        }
    )

    output = parse_review_output(raw)

    assert output.strengths == ["Clear updates"]
    assert output.gaps == ["Missed SMS"]
    assert output.review_text == "Good work"
