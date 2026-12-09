"""Token usage and dollar cost of every Messages API call the evals make."""

from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from anthropic import AsyncAnthropic
from anthropic.types import Message
from beartype import beartype

# Dollars per million input and output tokens.
PRICES_PER_MTOK: dict[str, tuple[Decimal, Decimal]] = {
    "claude-haiku-5-5": (Decimal("0.10"), Decimal("0.50")),
}
CACHE_WRITE_MULTIPLIER = Decimal("1.25")
CACHE_READ_MULTIPLIER = Decimal("0.1")
MILLION = Decimal(1_000_000)


@dataclass(frozen=True)
class Call:
    model: str
    input_tokens: int
    output_tokens: int
    cache_creation_input_tokens: int
    cache_read_input_tokens: int
    text: str
    stop_reason: str | None


class ModelMismatch(Exception):
    pass


@beartype
def cost_usd(call: Call) -> Decimal:
    if call.model not in PRICES_PER_MTOK:
        raise ValueError(f"No price for model {call.model}")
    input_price, output_price = PRICES_PER_MTOK[call.model]
    input_cost = (
        call.input_tokens
        + call.cache_creation_input_tokens * CACHE_WRITE_MULTIPLIER
        + call.cache_read_input_tokens * CACHE_READ_MULTIPLIER
    ) * input_price
    return (input_cost + call.output_tokens * output_price) / MILLION


@beartype
def check_model(requested: str, returned: str) -> None:
    if requested != returned:
        raise ModelMismatch(f"Asked for {requested}, the API answered with {returned}")


def _call_of(response: Message) -> Call:
    usage = response.usage
    return Call(
        model=response.model,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cache_creation_input_tokens=usage.cache_creation_input_tokens or 0,
        cache_read_input_tokens=usage.cache_read_input_tokens or 0,
        text="".join(block.text for block in response.content if block.type == "text"),
        stop_reason=response.stop_reason,
    )


@beartype
class UsageMeter:
    """Records every `messages.create` on this SDK instance.

    `take()` returns the calls made by the current asyncio task since its last `take()`, so cases
    running side by side never see each other's calls.
    """

    def __init__(self, sdk: AsyncAnthropic) -> None:
        self.calls: list[Call] = []
        self._bucket: ContextVar[list[Call] | None] = ContextVar("eval_calls", default=None)
        original = sdk.messages.create

        # Any: the SDK method is a large overload set; the wrapper forwards it unchanged.
        async def create(*args: Any, **kwargs: Any) -> Message:  # noqa: ANN401
            response: Message = await original(*args, **kwargs)
            call = _call_of(response)
            self.calls.append(call)
            self._task_bucket().append(call)
            check_model(str(kwargs.get("model", "")), response.model)
            return response

        setattr(sdk.messages, "create", create)  # noqa: B010

    def _task_bucket(self) -> list[Call]:
        bucket = self._bucket.get()
        if bucket is None:
            bucket = list[Call]()
            self._bucket.set(bucket)
        return bucket

    def peek(self) -> list[Call]:
        return list(self._task_bucket())

    def take(self) -> list[Call]:
        taken = list(self._task_bucket())
        self._bucket.set(list[Call]())
        return taken
