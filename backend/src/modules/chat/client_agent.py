from __future__ import annotations

import json
import logging
import re

from beartype import beartype
from pydantic import BaseModel, TypeAdapter, ValidationError

from src.core.config import settings
from src.core.llm import LLMClient, LLMError, LLMMessage
from src.core.text import without_nul
from src.modules.chat.models import Message, MessageRole
from src.modules.chat.prompts import USER_TAG, build_client_system_prompt
from src.modules.chat.schemas import AgreedTerms, ClientReply
from src.modules.library.models import LibraryOrder
from src.modules.orders.models import Order, OrderStatus

logger = logging.getLogger(__name__)

MAX_REPLY_TOKENS = 1024  # room for adaptive thinking plus a short JSON reply
MAX_REPLY_CHARS = 2000
# Like the review transcript cap: bounds the cost of a reply in a long chat.
MAX_HISTORY_CHARS = 24_000
DEFAULT_DELAY_SECONDS = 60
TERMS_STATUSES = frozenset({OrderStatus.NEGOTIATING, OrderStatus.AGREED})

FENCED = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL | re.IGNORECASE)
# Swapping every angle bracket (not stripping tags) means no tag of any spelling, nesting or
# attribute form can be rebuilt inside the wrapper.
NEUTRAL_BRACKETS = str.maketrans({"<": "‹", ">": "›"})
INT = TypeAdapter(int)


class _RawReply(BaseModel):
    text: str
    delay_seconds: object = None
    agreed_terms: object = None


def _wrap_user(content: str) -> str:
    return f"<{USER_TAG}>\n{content.translate(NEUTRAL_BRACKETS)}\n</{USER_TAG}>"


def _within_budget(history: list[Message], max_chars: int) -> list[Message]:
    """Keep the opening message (it frames the deal) and the newest messages that fit."""
    if len(history) <= 1:
        return history
    opening, rest = history[0], history[1:]
    budget = max_chars - len(opening.content)
    kept: list[Message] = []
    for message in reversed(rest):
        if kept and len(message.content) > budget:
            break
        budget -= len(message.content)
        kept.append(message)
    return [opening, *reversed(kept)]


def _to_llm_messages(history: list[Message]) -> list[LLMMessage]:
    turns: list[LLMMessage] = []
    for message in _within_budget(history, MAX_HISTORY_CHARS):
        if message.role == MessageRole.USER:
            role, content = "user", _wrap_user(message.content)
        elif message.role == MessageRole.CLIENT:
            role, content = "assistant", message.content
        else:
            continue
        if not turns and role == "assistant":
            continue
        if turns and turns[-1].role == role:
            turns[-1] = LLMMessage(role=role, content=f"{turns[-1].content}\n\n{content}")
        else:
            turns.append(LLMMessage(role=role, content=content))
    return turns


def _parse(raw: str) -> _RawReply | None:
    text = raw.strip()
    fenced = FENCED.match(text)
    if fenced:
        text = fenced.group(1)
    candidates = [text]
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        candidates.append(text[start : end + 1])  # JSON wrapped in prose
    for candidate in candidates:
        try:
            # strict=False tolerates literal newlines inside strings, a common model slip.
            return _RawReply.model_validate(json.loads(candidate, strict=False))
        except (ValueError, ValidationError):
            continue
    return None


def _delay(value: object) -> int:
    try:
        delay = INT.validate_python(value)
    except ValidationError:
        delay = DEFAULT_DELAY_SECONDS
    low, high = settings.client_reply_min_delay_seconds, settings.client_reply_max_delay_seconds
    return min(max(delay, low), high)


def _terms(value: object) -> AgreedTerms | None:
    if value is None:
        return None
    try:
        return AgreedTerms.model_validate(value)
    except ValidationError:
        return None


def _within_bounds(terms: AgreedTerms, library_order: LibraryOrder) -> bool:
    # Integer form of 0.5 * budget_min <= price <= 1.2 * budget_max.
    return (
        2 * terms.price_cents >= library_order.budget_min_cents
        and 10 * terms.price_cents <= 12 * library_order.budget_max_cents
        and 1 <= terms.deadline_days <= 2 * library_order.deadline_days
        and bool(terms.scope.strip())
    )


@beartype
class ClientAgent:
    def __init__(self, llm: LLMClient) -> None:
        self.llm = llm

    async def reply(
        self, order: Order, library_order: LibraryOrder, history: list[Message]
    ) -> ClientReply:
        raw = await self.llm.complete(
            build_client_system_prompt(library_order, order),
            _to_llm_messages(history),
            max_tokens=MAX_REPLY_TOKENS,
        )
        parsed = _parse(raw)
        text = without_nul(parsed.text if parsed else raw).strip()[:MAX_REPLY_CHARS].strip()
        if not text:
            raise LLMError("The client reply was empty")
        return ClientReply(
            text=text,
            delay_seconds=_delay(parsed.delay_seconds if parsed else None),
            agreed_terms=self._accepted_terms(order, library_order, parsed),
        )

    def _accepted_terms(
        self, order: Order, library_order: LibraryOrder, parsed: _RawReply | None
    ) -> AgreedTerms | None:
        if parsed is None or parsed.agreed_terms is None:
            return None
        if order.status not in TERMS_STATUSES:
            logger.warning(
                "Dropped agreed terms, order is not negotiating or agreed order_id=%s", order.id
            )
            return None
        terms = _terms(parsed.agreed_terms)
        if terms is None or not _within_bounds(terms, library_order):
            logger.warning(
                "Dropped agreed terms that are malformed or out of bounds order_id=%s", order.id
            )
            return None
        return terms.model_copy(update={"scope": without_nul(terms.scope).strip()})
