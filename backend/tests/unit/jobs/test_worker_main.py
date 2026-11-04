from __future__ import annotations

import json
import subprocess
import sys

import pytest
from src import worker
from src.core.config import settings
from src.core.jobs.worker import Worker
from src.modules.delivery.checker_runner import BACKEND_ROOT, CheckerRunner


async def test_worker_main_runs_the_checker_self_check_before_the_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    async def self_check(self: CheckerRunner) -> bool:
        calls.append("self_check")
        return False

    async def run_forever(self: Worker) -> None:
        calls.append("run_forever")
        limits.update(self.type_limits)

    limits: dict[str, int] = {}

    monkeypatch.setattr(CheckerRunner, "self_check", self_check)
    monkeypatch.setattr(Worker, "run_forever", run_forever)
    monkeypatch.setattr(settings, "env", "dev")

    await worker.main()

    # A failed self-check is logged by the runner; the worker still starts.
    assert calls == ["self_check", "run_forever"]
    assert limits == {"review_delivery": settings.checker_max_concurrency}


def test_importing_the_worker_alone_registers_every_job_type() -> None:
    # A fresh interpreter: in this process the test modules have imported the processors already.
    probe = (
        "import json, src.worker\n"
        "from src.core.jobs.processors import PROCESSOR_MAP\n"
        "print(json.dumps(sorted(PROCESSOR_MAP)))"
    )
    output = subprocess.run(
        [sys.executable, "-c", probe], cwd=BACKEND_ROOT, capture_output=True, check=True, text=True
    ).stdout

    assert json.loads(output) == [
        "apply_agreed_terms",
        "client_check_in",
        "client_patience",
        "client_reply",
        "create_portfolio_case",
        "deadline_reminder",
        "notify_client_message",
        "order_expire",
        "requirements_change",
        "review_delivery",
    ]
