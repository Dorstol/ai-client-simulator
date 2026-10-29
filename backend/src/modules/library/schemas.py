from __future__ import annotations

import re
from enum import StrEnum
from string import Formatter
from typing import Self

from pydantic import Field, field_validator, model_validator

from src.core.schemas import BaseSchema
from src.modules.library.models import Difficulty, Persona

SLUG_PATTERN = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


class ChecklistKind(StrEnum):
    AUTO = "auto"
    AI = "ai"


class ChecklistItem(BaseSchema):
    id: str = Field(min_length=1)
    description: str = Field(min_length=1)
    kind: ChecklistKind
    scenario: str | None = None
    args: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _auto_requires_scenario(self) -> Self:
        if self.kind is ChecklistKind.AUTO and not (self.scenario and self.scenario.strip()):
            raise ValueError(f"checklist item '{self.id}' of kind auto requires a scenario")
        return self


class SyncResult(BaseSchema):
    inserted: int
    updated: int
    unchanged: int
    deactivated: int


def normalize_stacks(stacks: list[str]) -> list[str]:
    cleaned = (stack.strip().lower() for stack in stacks)
    return list(dict.fromkeys(stack for stack in cleaned if stack))


def template_fields(template: str) -> set[str]:
    return {name for _, name, _, _ in Formatter().parse(template) if name}


class LibraryOrderCreate(BaseSchema):
    slug: str
    specialty: str = Field(min_length=1)
    stacks: list[str]
    difficulty: Difficulty
    budget_min_cents: int = Field(gt=0)
    budget_max_cents: int = Field(gt=0)
    deadline_days: int = Field(ge=1)
    title_template: str = Field(min_length=1)
    brief_template: str = Field(min_length=1)
    placeholders: dict[str, list[str]] = Field(default_factory=dict)
    persona: Persona
    gotchas: list[str] = Field(min_length=1)
    checklist: list[ChecklistItem] = Field(min_length=1)
    change_request: str | None = None

    @field_validator("slug")
    @classmethod
    def _slug_is_kebab_case(cls, value: str) -> str:
        if not SLUG_PATTERN.fullmatch(value):
            raise ValueError("slug must be lowercase kebab-case")
        return value

    @field_validator("specialty")
    @classmethod
    def _normalize_specialty(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not normalized:
            raise ValueError("specialty must not be blank")
        return normalized

    @field_validator("stacks")
    @classmethod
    def _normalize_stacks(cls, value: list[str]) -> list[str]:
        normalized = normalize_stacks(value)
        if not normalized:
            raise ValueError("stacks must contain at least one non-blank stack")
        return normalized

    @field_validator("gotchas")
    @classmethod
    def _gotchas_not_blank(cls, value: list[str]) -> list[str]:
        if any(not gotcha.strip() for gotcha in value):
            raise ValueError("gotchas must not contain blank entries")
        return value

    @field_validator("placeholders")
    @classmethod
    def _placeholder_values_non_empty(cls, value: dict[str, list[str]]) -> dict[str, list[str]]:
        for key, options in value.items():
            if not options:
                raise ValueError(f"placeholders.{key} must be a non-empty list of strings")
        return value

    @model_validator(mode="after")
    def _cross_field_rules(self) -> Self:
        if self.budget_min_cents > self.budget_max_cents:
            raise ValueError("budget_min_cents must not exceed budget_max_cents")
        if self.persona is Persona.CHANGES_REQUIREMENTS and not (
            self.change_request and self.change_request.strip()
        ):
            raise ValueError("change_request is required for persona changes_requirements")
        if not any(item.kind is ChecklistKind.AUTO for item in self.checklist):
            raise ValueError(
                "checklist needs at least one automatic item; ai items are context only"
            )
        ids = [item.id for item in self.checklist]
        if len(set(ids)) != len(ids):
            raise ValueError("checklist item ids must be unique")
        used = template_fields(self.title_template) | template_fields(self.brief_template)
        missing = sorted(used - self.placeholders.keys())
        if missing:
            raise ValueError(f"placeholders missing for template fields: {', '.join(missing)}")
        return self
