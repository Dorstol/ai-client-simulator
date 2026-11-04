from __future__ import annotations

import pytest
from src import worker
from src.core.config import settings
from src.core.jobs.worker import Worker
from src.modules.delivery.checker_runner import CheckerRunner


async def test_worker_main_runs_the_checker_self_check_before_the_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    async def self_check(self: CheckerRunner) -> bool:
        calls.append("self_check")
        return False

    async def run_forever(self: Worker) -> None:
        calls.append("run_forever")

    monkeypatch.setattr(CheckerRunner, "self_check", self_check)
    monkeypatch.setattr(Worker, "run_forever", run_forever)
    monkeypatch.setattr(settings, "env", "dev")

    await worker.main()

    # A failed self-check is logged by the runner; the worker still starts.
    assert calls == ["self_check", "run_forever"]
