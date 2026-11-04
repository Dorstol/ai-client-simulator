from __future__ import annotations

import json
import re
from typing import cast

from beartype import beartype
from pydantic import ValidationError

from src.core.llm import LLMClient, LLMMessage
from src.core.text import without_nul
from src.modules.review.exceptions import ReviewOutputInvalid
from src.modules.review.review_prompt import REVIEW_SYSTEM_PROMPT
from src.modules.review.schemas import (
    MAX_ITEM_CHARS,
    MAX_LIST_ITEMS,
    MAX_REVIEW_CHARS,
    ReviewOutput,
)

MAX_REVIEW_TOKENS = 2048
FENCED = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL | re.IGNORECASE)


def _clip_list(value: object) -> object:
    if not isinstance(value, list):
        return value
    items = [
        without_nul(item).strip()[:MAX_ITEM_CHARS] if isinstance(item, str) else item
        for item in cast(list[object], value)
    ]
    return items[:MAX_LIST_ITEMS]


def _validate(data: object) -> ReviewOutput | None:
    if not isinstance(data, dict):
        return None
    clipped = dict(cast(dict[str, object], data))
    clipped["strengths"] = _clip_list(clipped.get("strengths"))
    clipped["gaps"] = _clip_list(clipped.get("gaps"))
    text = clipped.get("review_text")
    if isinstance(text, str):
        clipped["review_text"] = without_nul(text).strip()[:MAX_REVIEW_CHARS]
    try:
        return ReviewOutput.model_validate(clipped)
    except ValidationError:
        return None


@beartype
def parse_review_output(raw: str) -> ReviewOutput:
    text = raw.strip()
    fenced = FENCED.match(text)
    if fenced:
        text = fenced.group(1)
    candidates = [text]
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        candidates.append(text[start : end + 1])
    for candidate in candidates:
        try:
            parsed = _validate(json.loads(candidate, strict=False))
        except ValueError:
            continue
        if parsed is not None:
            return parsed
    raise ReviewOutputInvalid()


@beartype
class ReviewAgent:
    def __init__(self, llm: LLMClient) -> None:
        self.llm = llm

    async def review(self, review_input: str) -> ReviewOutput:
        raw = await self.llm.complete(
            REVIEW_SYSTEM_PROMPT,
            [LLMMessage(role="user", content=review_input)],
            max_tokens=MAX_REVIEW_TOKENS,
        )
        return parse_review_output(raw)
