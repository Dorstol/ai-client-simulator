from __future__ import annotations

from beartype import beartype


@beartype
def without_nul(text: str) -> str:
    """PostgreSQL text and JSONB cannot store NUL; user, model and page text may contain it."""
    return text.replace("\x00", "")
