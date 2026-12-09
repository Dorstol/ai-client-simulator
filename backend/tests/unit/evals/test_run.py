from __future__ import annotations

import json
from pathlib import Path
from typing import cast

import pytest
from anthropic import AsyncAnthropic
from evals.run import main, run_evals

from tests.unit.evals.conftest import GARBLED_TEXT


def sdk_for(url: str) -> AsyncAnthropic:
    return AsyncAnthropic(base_url=url, api_key="fake", max_retries=0)


def rows_in(out_dir: Path) -> list[dict[str, object]]:
    lines = (out_dir / "results.jsonl").read_text().splitlines()
    return [json.loads(line) for line in lines]


async def test_run_writes_one_ok_row_per_case(fake_claude_url: str, tmp_path: Path) -> None:
    await run_evals(sdk_for(fake_claude_url), reps=3, only="chat", pilot=True, out_dir=tmp_path)

    rows = rows_in(tmp_path)
    assert len(rows) == 6
    assert {row["status"] for row in rows} == {"ok"}
    assert all(cast(dict[str, float], row["grade"])["format_ok"] == 1.0 for row in rows)


async def test_run_resumes_without_duplicates(fake_claude_url: str, tmp_path: Path) -> None:
    for _ in range(2):
        await run_evals(sdk_for(fake_claude_url), reps=1, only="chat", pilot=True, out_dir=tmp_path)

    assert len(rows_in(tmp_path)) == 6


async def test_api_error_rows_are_errors(failing_server_url: str, tmp_path: Path) -> None:
    summary = await run_evals(
        sdk_for(failing_server_url), reps=1, only="chat", pilot=True, out_dir=tmp_path
    )

    assert {row["status"] for row in rows_in(tmp_path)} == {"error"}
    assert "| chat | format_ok | n/a | 0 | 6 |" in summary.read_text()


async def test_unusable_review_output_fails_format_ok(
    garbled_server_url: str, tmp_path: Path
) -> None:
    summary = await run_evals(
        sdk_for(garbled_server_url), reps=1, only="review", pilot=True, out_dir=tmp_path
    )

    rows = rows_in(tmp_path)
    assert {row["status"] for row in rows} == {"ok"}
    assert {cast(dict[str, float], row["grade"])["format_ok"] for row in rows} == {0.0}
    assert {row["raw"] for row in rows} == {GARBLED_TEXT}
    assert "| review | format_ok | 0% | 4 | 0 |" in summary.read_text()


async def test_rerun_retries_error_rows(
    failing_server_url: str, fake_claude_url: str, tmp_path: Path
) -> None:
    await run_evals(sdk_for(failing_server_url), reps=1, only="chat", pilot=True, out_dir=tmp_path)

    await run_evals(sdk_for(fake_claude_url), reps=1, only="chat", pilot=True, out_dir=tmp_path)

    rows = rows_in(tmp_path)
    assert len(rows) == 6
    assert {row["status"] for row in rows} == {"ok"}


def test_refuses_non_anthropic_base_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://localhost:8090")

    with pytest.raises(SystemExit) as exit_info:
        main([])

    assert exit_info.value.code not in (0, None)
