from __future__ import annotations

from pathlib import Path

import pytest
from src.modules.library.exceptions import LibraryValidationError
from src.modules.library.loader import LibraryLoader
from src.modules.library.models import Difficulty, Persona

from tests.unit.library.conftest import WriteOrder


def test_load_valid_entry_normalizes_stacks(tmp_path: Path, write_order: WriteOrder) -> None:
    write_order(tmp_path)

    [order] = LibraryLoader().load_dir(tmp_path)

    assert order.slug == "landing-page-bakery"
    assert order.stacks == ["html", "css"]
    assert order.difficulty is Difficulty.EASY
    assert order.persona is Persona.POLITE
    assert order.checklist[0].args == {"text": "Hello"}
    assert order.checklist[1].args == {}


def test_load_rejects_entry_without_checklist(tmp_path: Path, write_order: WriteOrder) -> None:
    write_order(tmp_path, checklist=[])

    with pytest.raises(LibraryValidationError, match="order.yaml.*landing-page-bakery"):
        LibraryLoader().load_dir(tmp_path)


def test_load_rejects_budget_min_above_max(tmp_path: Path, write_order: WriteOrder) -> None:
    write_order(tmp_path, budget_min_cents=20000, budget_max_cents=10000)

    with pytest.raises(LibraryValidationError, match="budget_min_cents"):
        LibraryLoader().load_dir(tmp_path)


def test_load_rejects_entry_without_gotchas(tmp_path: Path, write_order: WriteOrder) -> None:
    write_order(tmp_path, gotchas=[])

    with pytest.raises(LibraryValidationError, match="gotchas"):
        LibraryLoader().load_dir(tmp_path)


def test_load_requires_change_request_for_changes_requirements_persona(
    tmp_path: Path, write_order: WriteOrder
) -> None:
    write_order(tmp_path, persona="changes_requirements")

    with pytest.raises(LibraryValidationError, match="change_request"):
        LibraryLoader().load_dir(tmp_path)


def test_load_accepts_change_request_for_changes_requirements_persona(
    tmp_path: Path, write_order: WriteOrder
) -> None:
    write_order(tmp_path, persona="changes_requirements", change_request="Add a blog page")

    [order] = LibraryLoader().load_dir(tmp_path)

    assert order.change_request == "Add a blog page"


def test_load_requires_scenario_for_auto_items(tmp_path: Path, write_order: WriteOrder) -> None:
    write_order(tmp_path, checklist=[{"id": "x", "description": "d", "kind": "auto"}])

    with pytest.raises(LibraryValidationError, match="scenario"):
        LibraryLoader().load_dir(tmp_path)


def test_load_requires_at_least_one_auto_item(tmp_path: Path, write_order: WriteOrder) -> None:
    write_order(tmp_path, checklist=[{"id": "x", "description": "d", "kind": "ai"}])

    with pytest.raises(LibraryValidationError, match="automatic"):
        LibraryLoader().load_dir(tmp_path)


def test_load_rejects_duplicate_checklist_ids(tmp_path: Path, write_order: WriteOrder) -> None:
    item = {"id": "same", "description": "d", "kind": "auto", "scenario": "page_has_title"}
    write_order(tmp_path, checklist=[item, item])

    with pytest.raises(LibraryValidationError, match="unique"):
        LibraryLoader().load_dir(tmp_path)


@pytest.mark.parametrize(
    "overrides",
    [
        {"budget_min_cents": 0},
        {"budget_max_cents": -1},
        {"deadline_days": 0},
        {"stacks": []},
        {"stacks": ["  "]},
        {"slug": "Not Kebab"},
        {"slug": "trailing-"},
    ],
)
def test_load_rejects_invalid_scalars(
    tmp_path: Path, write_order: WriteOrder, overrides: dict[str, object]
) -> None:
    write_order(tmp_path, **overrides)

    with pytest.raises(LibraryValidationError, match="order.yaml"):
        LibraryLoader().load_dir(tmp_path)


def test_load_rejects_placeholder_missing_from_mapping(
    tmp_path: Path, write_order: WriteOrder
) -> None:
    write_order(tmp_path, brief_template="Need a site for {business} in {city}")

    with pytest.raises(LibraryValidationError, match="city"):
        LibraryLoader().load_dir(tmp_path)


@pytest.mark.parametrize("placeholders", [{"business": []}, {"business": "a bakery"}])
def test_load_rejects_bad_placeholder_values(
    tmp_path: Path, write_order: WriteOrder, placeholders: dict[str, object]
) -> None:
    write_order(tmp_path, placeholders=placeholders)

    with pytest.raises(LibraryValidationError, match="placeholders"):
        LibraryLoader().load_dir(tmp_path)


def test_load_rejects_duplicate_slug_across_files(tmp_path: Path, write_order: WriteOrder) -> None:
    write_order(tmp_path, "a.yaml")
    write_order(tmp_path, "b.yaml")

    with pytest.raises(LibraryValidationError, match="b.yaml.*duplicate slug.*a.yaml"):
        LibraryLoader().load_dir(tmp_path)


def test_load_uses_safe_load_and_rejects_python_tags(tmp_path: Path) -> None:
    (tmp_path / "evil.yaml").write_text(
        "slug: !!python/object/apply:os.getcwd []\n", encoding="utf-8"
    )

    with pytest.raises(LibraryValidationError, match="evil.yaml"):
        LibraryLoader().load_dir(tmp_path)


def test_load_rejects_non_mapping_document(tmp_path: Path) -> None:
    (tmp_path / "list.yaml").write_text("- a\n- b\n", encoding="utf-8")

    with pytest.raises(LibraryValidationError, match="list.yaml"):
        LibraryLoader().load_dir(tmp_path)


def test_load_ignores_non_yaml_files(tmp_path: Path, write_order: WriteOrder) -> None:
    (tmp_path / ".gitkeep").touch()
    write_order(tmp_path)

    assert len(LibraryLoader().load_dir(tmp_path)) == 1


def test_load_missing_directory_fails(tmp_path: Path) -> None:
    with pytest.raises(LibraryValidationError, match="not a directory"):
        LibraryLoader().load_dir(tmp_path / "nope")


def test_load_reports_all_invalid_files(tmp_path: Path, write_order: WriteOrder) -> None:
    write_order(tmp_path, "a.yaml", slug="a-one", gotchas=[])
    write_order(tmp_path, "b.yaml", slug="b-one", checklist=[])

    with pytest.raises(LibraryValidationError) as excinfo:
        LibraryLoader().load_dir(tmp_path)

    assert "a.yaml" in excinfo.value.message
    assert "b.yaml" in excinfo.value.message


@pytest.mark.parametrize("filename", ["order.yml", "ORDER.YAML", "order.Yml"])
def test_load_accepts_yml_and_uppercase_extensions(
    tmp_path: Path, write_order: WriteOrder, filename: str
) -> None:
    write_order(tmp_path, filename)

    assert len(LibraryLoader().load_dir(tmp_path)) == 1
