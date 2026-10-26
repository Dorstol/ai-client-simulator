from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
import yaml
from sqlalchemy.ext.asyncio import AsyncSession
from src.modules.library.repository import LibraryRepository
from src.modules.library.service import LibraryService

type WriteOrder = Callable[..., Path]


def base_entry() -> dict[str, object]:
    return {
        "slug": "landing-page-bakery",
        "specialty": "web_developer",
        "stacks": ["HTML", " css", "html"],
        "difficulty": "easy",
        "budget_min_cents": 5000,
        "budget_max_cents": 15000,
        "deadline_days": 5,
        "title_template": "Landing page for {business}",
        "brief_template": "We are {business}. We need a one-page site.",
        "placeholders": {"business": ["a bakery", "a gym"]},
        "persona": "polite",
        "gotchas": ["Client forgets to send the logo"],
        "checklist": [
            {
                "id": "has-title",
                "description": "Page has a title",
                "kind": "auto",
                "scenario": "page_has_title",
                "args": {"text": "Hello"},
            },
            {"id": "looks-good", "description": "Looks good", "kind": "ai"},
        ],
    }


@pytest.fixture
def write_order() -> WriteOrder:
    def _write(
        directory: Path,
        filename: str = "order.yaml",
        drop: tuple[str, ...] = (),
        **overrides: object,
    ) -> Path:
        entry = base_entry() | overrides
        for key in drop:
            entry.pop(key)
        path = directory / filename
        path.write_text(yaml.safe_dump(entry, sort_keys=False), encoding="utf-8")
        return path

    return _write


@pytest.fixture
def library_repo(db_session: AsyncSession) -> LibraryRepository:
    return LibraryRepository(db_session)


@pytest.fixture
def library_service(db_session: AsyncSession, library_repo: LibraryRepository) -> LibraryService:
    return LibraryService(db_session, library_repo)
