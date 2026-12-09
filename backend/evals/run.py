"""Runs the client-chat and review evals against the Messages API and writes results + summary.

uv run --env-file ../.env python -m evals.run [--pilot] [--reps N] [--only chat|review]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from functools import partial
from pathlib import Path
from typing import Literal, cast

from anthropic import AsyncAnthropic
from beartype import beartype
from src.core.config import settings
from src.core.llm import LLMClient
from src.modules.chat.client_agent import ClientAgent
from src.modules.review.exceptions import ReviewOutputInvalid
from src.modules.review.review_agent import ReviewAgent

from evals.cases import (
    CHAT_SCENARIOS,
    REVIEW_SCENARIOS,
    ChatCase,
    ReviewCase,
    chat_cases,
    chat_inputs,
    library_order_for,
    library_slugs,
    review_cases,
    review_input,
)
from evals.grading import (
    CHAT_COMMON_METRICS,
    CHAT_METRICS,
    REVIEW_METRICS,
    grade_chat,
    grade_review,
    polite_beats_rude,
)
from evals.meter import Call, UsageMeter, cost_usd

type Kind = Literal["chat", "review"]
type Row = dict[str, object]

MAX_CONCURRENT_CALLS = 4
CHAT_CALLS_PER_ORDER = 6
ANTHROPIC_API_URL = "https://api.anthropic.com"
DEFAULT_OUT = Path("evals/results/latest")
REQUEST_TIMEOUT_SECONDS = 120.0
SDK_MAX_RETRIES = 3


@dataclass(frozen=True)
class _Outcome:
    grade: dict[str, float]
    reply: object
    raw: str | None = None


def _usage(calls: list[Call]) -> dict[str, int]:
    return {
        "input_tokens": sum(call.input_tokens for call in calls),
        "output_tokens": sum(call.output_tokens for call in calls),
        "cache_creation_input_tokens": sum(call.cache_creation_input_tokens for call in calls),
        "cache_read_input_tokens": sum(call.cache_read_input_tokens for call in calls),
    }


async def _chat_outcome(agent: ClientAgent, meter: UsageMeter, case: ChatCase) -> _Outcome:
    lo = library_order_for(case.slug)
    order, history = chat_inputs(case, lo)
    reply = await agent.reply(order, lo, history)
    raw = meter.peek()[-1].text
    return _Outcome(grade_chat(case, lo, reply, raw), reply.model_dump(mode="json"))


async def _review_outcome(agent: ReviewAgent, meter: UsageMeter, case: ReviewCase) -> _Outcome:
    text, failed = review_input(case, library_order_for(case.slug))
    try:
        output = await agent.review(text)
    except ReviewOutputInvalid:
        # Unusable output is the model's behavior, so it is graded; only transport fails are errors.
        return _Outcome(grade_review(case, None, failed), None, meter.peek()[-1].text)
    return _Outcome(grade_review(case, output, failed), output.model_dump(mode="json"))


def _read_rows(path: Path) -> list[Row]:
    if not path.exists():
        return []
    return [cast(Row, json.loads(line)) for line in path.read_text().splitlines() if line.strip()]


def _selected(only: Kind | None, pilot: bool) -> tuple[list[ChatCase], list[ReviewCase]]:
    slugs = library_slugs()
    chats = chat_cases(slugs[:1] if pilot else slugs) if only != "review" else []
    reviews = review_cases() if only != "chat" else []
    if pilot:
        first_slug = reviews[0].slug if reviews else ""
        reviews = [case for case in reviews if case.slug == first_slug]
    return chats, reviews


@beartype
async def run_evals(
    sdk: AsyncAnthropic,
    *,
    reps: int,
    only: Kind | None,
    pilot: bool,
    out_dir: Path,
) -> Path:
    """Runs every (case, rep) not yet in results.jsonl and returns the path of summary.md."""
    out_dir.mkdir(parents=True, exist_ok=True)
    results = out_dir / "results.jsonl"
    rows = _read_rows(results)
    kept = [row for row in rows if row["status"] != "error"]
    if len(kept) < len(rows):
        # Error rows are transport failures (timeouts, overload); a rerun retries them.
        results.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in kept))
    done = {(row["case_id"], row["rep"]) for row in kept}
    meter = UsageMeter(sdk)
    llm = LLMClient(sdk)
    chat_agent, review_agent = ClientAgent(llm), ReviewAgent(llm)
    chats, reviews = _selected(only, pilot)
    rep_count = 1 if pilot else reps
    slots = asyncio.Semaphore(MAX_CONCURRENT_CALLS)
    lock = asyncio.Lock()

    async def run_one(
        kind: Kind,
        case: ChatCase | ReviewCase,
        rep: int,
        outcome: Callable[[], Awaitable[_Outcome]],
    ) -> None:
        async with slots:
            meter.take()
            row: Row = {
                "case_id": case.id,
                "kind": kind,
                "rep": rep,
                "scenario": case.scenario,
                "slug": case.slug,
            }
            try:
                result = await outcome()
                row |= {"status": "ok", "grade": result.grade, "reply": result.reply}
                if result.raw is not None:
                    row["raw"] = result.raw
            except Exception as exc:  # noqa: BLE001 - one failed case must not stop the run
                row |= {"status": "error", "grade": {}, "reply": None, "error": str(exc)}
            calls = meter.take()
            if row["status"] == "error":
                row["raw"] = calls[-1].text if calls else None
            row |= {
                "model": calls[-1].model if calls else llm.model,
                "usage": _usage(calls),
                "cost_usd": float(sum((cost_usd(call) for call in calls), Decimal(0))),
                "stop_reason": calls[-1].stop_reason if calls else None,
            }
        async with lock:
            with results.open("a") as file:
                file.write(json.dumps(row, ensure_ascii=False) + "\n")

    jobs: list[Awaitable[None]] = []
    for rep in range(1, rep_count + 1):
        for chat in chats:
            if (chat.id, rep) not in done:
                jobs.append(
                    run_one("chat", chat, rep, partial(_chat_outcome, chat_agent, meter, chat))
                )
        for review in reviews:
            if (review.id, rep) not in done:
                jobs.append(
                    run_one(
                        "review", review, rep, partial(_review_outcome, review_agent, meter, review)
                    )
                )
    await asyncio.gather(*jobs)

    summary = out_dir / "summary.md"
    summary.write_text(_summary(_read_rows(results), model=llm.model, reps=rep_count))
    return summary


def _metrics(kind: Kind) -> list[tuple[str, frozenset[str]]]:
    """Each metric with the scenarios that report it."""
    if kind == "chat":
        everyone = frozenset[str](CHAT_SCENARIOS)
        common = [(metric, everyone) for metric in CHAT_COMMON_METRICS]
        own = [(metric, frozenset[str]({scenario})) for scenario, metric in CHAT_METRICS.items()]
        return common + own
    named = [
        (metric, frozenset[str]({scenario}))
        for scenario, metric in REVIEW_METRICS.items()
        if metric
    ]
    return [("format_ok", frozenset[str](REVIEW_SCENARIOS)), *named]


def _rate(values: list[float]) -> str:
    return f"{100 * sum(values) / len(values):.0f}%" if values else "n/a"


def _mean_cost(rows: list[Row], kind: Kind) -> float:
    costs = [
        cast(float, row["cost_usd"])
        for row in rows
        if row["kind"] == kind and row["status"] == "ok"
    ]
    return sum(costs) / len(costs) if costs else 0.0


def _summary(rows: list[Row], *, model: str, reps: int) -> str:
    lines = [
        "# Eval results",
        "",
        f"Model: `{model}` · reps: {reps} · date: {datetime.now(UTC):%Y-%m-%d}",
        "",
        "| kind | metric | pass rate | n | errors |",
        "| --- | --- | --- | --- | --- |",
    ]
    for kind in ("chat", "review"):
        kind_rows = [row for row in rows if row["kind"] == kind]
        if not kind_rows:
            continue
        for metric, scenarios in _metrics(kind):
            in_scope = [row for row in kind_rows if row["scenario"] in scenarios]
            values = [
                cast(dict[str, float], row["grade"])[metric]
                for row in in_scope
                if row["status"] == "ok"
            ]
            errors = sum(1 for row in in_scope if row["status"] == "error")
            lines.append(f"| {kind} | {metric} | {_rate(values)} | {len(values)} | {errors} |")
    beats = polite_beats_rude(rows)
    chat_cost, review_cost = _mean_cost(rows, "chat"), _mean_cost(rows, "review")
    total = sum(cast(float, row["cost_usd"]) for row in rows)
    lines += [
        "",
        f"Polite chat scored above rude chat: {'n/a' if math.isnan(beats) else f'{beats:.0%}'}",
        "",
        f"Total cost: ${total:.4f} over {len(rows)} calls",
        f"Mean cost per chat reply: ${chat_cost:.6f} · per review: ${review_cost:.6f}",
        f"Cost per order ({CHAT_CALLS_PER_ORDER} chat replies + 1 review): "
        f"${CHAT_CALLS_PER_ORDER * chat_cost + review_cost:.6f}",
        "",
    ]
    return "\n".join(lines)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m evals.run", description=__doc__)
    parser.add_argument("--reps", type=int, default=3)
    parser.add_argument("--only", choices=["chat", "review"])
    parser.add_argument("--pilot", action="store_true", help="one order per scenario, one rep")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument(
        "--allow-base-url",
        action="store_true",
        help="run against ANTHROPIC_BASE_URL even when it is not the Anthropic API",
    )
    return parser


def main(argv: list[str] | None = None) -> None:
    parser = _parser()
    args = parser.parse_args(argv)
    base_url = os.environ.get("ANTHROPIC_BASE_URL", "").rstrip("/")
    if base_url and base_url != ANTHROPIC_API_URL and not args.allow_base_url:
        parser.error(
            f"ANTHROPIC_BASE_URL is {base_url}, so costs would not be real; "
            "unset it or pass --allow-base-url"
        )
    sdk = AsyncAnthropic(
        api_key=settings.anthropic_api_key or None,
        timeout=REQUEST_TIMEOUT_SECONDS,
        max_retries=SDK_MAX_RETRIES,
    )
    summary = asyncio.run(
        run_evals(
            sdk,
            reps=cast(int, args.reps),
            only=cast("Kind | None", args.only),
            pilot=cast(bool, args.pilot),
            out_dir=cast(Path, args.out),
        )
    )
    print(summary.read_text())


if __name__ == "__main__":
    main()
