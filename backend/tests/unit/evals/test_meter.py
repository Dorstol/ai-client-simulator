from __future__ import annotations

from decimal import Decimal

import pytest
from anthropic import AsyncAnthropic
from evals.meter import Call, ModelMismatch, UsageMeter, check_model, cost_usd
from src.core.llm import LLMClient, LLMMessage

MODEL = "claude-haiku-5-5"


def call(**tokens: int) -> Call:
    counts = {"input": 0, "output": 0, "cache_write": 0, "cache_read": 0} | tokens
    return Call(
        MODEL,
        counts["input"],
        counts["output"],
        counts["cache_write"],
        counts["cache_read"],
        "",
        "end_turn",
    )


def test_cost_usd_one_million_each() -> None:
    assert cost_usd(call(input=1_000_000, output=1_000_000)) == Decimal("0.60")


@pytest.mark.parametrize(
    ("tokens", "expected"),
    [({"cache_write": 1_000_000}, Decimal("0.125")), ({"cache_read": 1_000_000}, Decimal("0.01"))],
)
def test_cost_usd_counts_cache_writes_and_reads(tokens: dict[str, int], expected: Decimal) -> None:
    assert cost_usd(call(**tokens)) == expected


def test_cost_usd_rejects_unknown_model() -> None:
    with pytest.raises(ValueError):
        cost_usd(Call("claude-unknown", 1, 1, 0, 0, "", "end_turn"))


def test_check_model_raises_on_substitution() -> None:
    with pytest.raises(ModelMismatch):
        check_model(MODEL, "claude-other")


async def test_meter_records_usage_from_responses(fake_claude_url: str) -> None:
    sdk = AsyncAnthropic(base_url=fake_claude_url, api_key="fake", max_retries=0)
    meter = UsageMeter(sdk)

    await LLMClient(sdk, model=MODEL).complete(
        "You are a client.", [LLMMessage(role="user", content="Hello")], max_tokens=64
    )

    assert len(meter.calls) == 1
    assert meter.calls[0].input_tokens > 0
    assert meter.calls[0].model == MODEL
