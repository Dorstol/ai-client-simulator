from __future__ import annotations

from enum import StrEnum

from src.core.models import enum_values


class Color(StrEnum):
    DARK_RED = "dark_red"
    BLUE = "blue"


def test_enum_values_returns_member_values_not_names() -> None:
    assert enum_values(Color) == ["dark_red", "blue"]
