from __future__ import annotations

from src.core.schemas import BaseSchema, CleanStr
from src.core.text import without_nul


def test_without_nul_removes_every_nul_character() -> None:
    assert without_nul("a\x00b\x00\x00c") == "abc"
    assert without_nul("plain") == "plain"


class Sample(BaseSchema):
    text: CleanStr
    items: list[CleanStr]


def test_clean_str_strips_nul_at_validation() -> None:
    sample = Sample.model_validate({"text": "hi\x00", "items": ["\x00x"]})

    assert (sample.text, sample.items) == ("hi", ["x"])
