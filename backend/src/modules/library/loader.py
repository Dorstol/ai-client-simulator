from __future__ import annotations

from pathlib import Path
from typing import cast

import yaml
from beartype import beartype
from pydantic import ValidationError

from src.modules.library.exceptions import LibraryValidationError
from src.modules.library.schemas import LibraryOrderCreate

YAML_SUFFIXES = {".yaml", ".yml"}


def _slug_of(raw: dict[str, object]) -> str:
    slug = raw.get("slug")
    return slug if isinstance(slug, str) else "?"


def _describe(error: ValidationError) -> str:
    parts: list[str] = []
    for detail in error.errors():
        location = ".".join(str(part) for part in detail["loc"])
        parts.append(f"{location}: {detail['msg']}" if location else detail["msg"])
    return "; ".join(parts)


@beartype
class LibraryLoader:
    def load_dir(self, path: Path) -> list[LibraryOrderCreate]:
        if not path.is_dir():
            raise LibraryValidationError(f"{path} is not a directory")
        orders: list[LibraryOrderCreate] = []
        files_by_slug: dict[str, Path] = {}
        errors: list[str] = []
        for file in sorted(
            p for p in path.iterdir() if p.is_file() and p.suffix.lower() in YAML_SUFFIXES
        ):
            try:
                order = self._load_file(file)
            except LibraryValidationError as exc:
                errors.append(exc.message)
                continue
            if order.slug in files_by_slug:
                errors.append(
                    f"{file.name} (slug '{order.slug}'): duplicate slug, "
                    f"already defined in {files_by_slug[order.slug].name}"
                )
                continue
            files_by_slug[order.slug] = file
            orders.append(order)
        if errors:
            raise LibraryValidationError("\n".join(errors))
        return orders

    def _load_file(self, file: Path) -> LibraryOrderCreate:
        try:
            loaded: object = yaml.safe_load(file.read_text(encoding="utf-8"))
        except (yaml.YAMLError, UnicodeDecodeError) as exc:
            raise LibraryValidationError(f"{file.name} (slug '?'): invalid YAML: {exc}") from exc
        if not isinstance(loaded, dict):
            raise LibraryValidationError(f"{file.name} (slug '?'): document must be a mapping")
        raw = cast(dict[str, object], loaded)
        try:
            return LibraryOrderCreate.model_validate(raw)
        except ValidationError as exc:
            raise LibraryValidationError(
                f"{file.name} (slug '{_slug_of(raw)}'): {_describe(exc)}"
            ) from exc
