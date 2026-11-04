from __future__ import annotations

import asyncio
import logging
import os
import sys
import textwrap
import time
from pathlib import Path

import pytest
from src.modules.delivery.checker_protocol import (
    CHILD_MODULE,
    EXIT_BAD_REQUEST,
    EXIT_CHECK_CRASHED,
    EXIT_RESOURCE_LIMIT,
    EXIT_UNAVAILABLE,
    NO_SANDBOX_ARG,
    SELF_CHECK_ARG,
)
from src.modules.delivery.checker_runner import (
    BACKEND_ROOT,
    CRASHED,
    RESOURCE_LIMITS,
    TIMED_OUT,
    CheckerRunner,
)
from src.modules.delivery.exceptions import CheckerUnavailable
from src.modules.delivery.schemas import AutoCheckReport
from src.modules.delivery.url_guard import UrlGuard
from src.modules.library.schemas import ChecklistItem, ChecklistKind

from tests.unit.delivery.conftest import PUBLIC_IP, StubResolver

SITE_URL = "https://site.example/"
CHECKLIST = [
    ChecklistItem(id="loads", description="loads", kind=ChecklistKind.AUTO, scenario="page_loads"),
    ChecklistItem(id="tone", description="Friendly tone", kind=ChecklistKind.AI),
    ChecklistItem(
        id="brand",
        description="brand",
        kind=ChecklistKind.AUTO,
        scenario="page_has_text",
        args={"text": "sunrise"},
    ),
]
AUTO_IDS = ["loads", "brand"]

# A stand-in child: reads the request and answers with every auto item passed.
ECHO = """
import json, os, sys, time
request = json.load(sys.stdin)
time.sleep(DELAY)
evidence = EVIDENCE
items = [{"id": item["id"], "passed": True, "evidence": evidence} for item in request["items"]]
sys.stdout.write(json.dumps({"reachable": True, "items": items, "lighthouse": None}))
"""


def fake_child(source: str, *args: str) -> tuple[str, ...]:
    return (sys.executable, "-c", textwrap.dedent(source), *args)


def echo_child(evidence: str = "request['url']", *, delay: float = 0.0) -> tuple[str, ...]:
    return fake_child(ECHO.replace("DELAY", repr(delay)).replace("EVIDENCE", evidence))


def public_guard() -> UrlGuard:
    return UrlGuard(resolver=StubResolver.static({"site.example": [PUBLIC_IP]}))


def make_runner(
    command: tuple[str, ...], *, timeout_seconds: float = 30.0, started: list[int] | None = None
) -> CheckerRunner:
    return CheckerRunner(
        public_guard(),
        command=command,
        timeout_seconds=timeout_seconds,
        lighthouse=False,
        on_started=None if started is None else started.append,
    )


def failed_with(report: AutoCheckReport, evidence: str) -> bool:
    return (
        not report.reachable
        and [item.id for item in report.items] == AUTO_IDS
        and all(not item.passed and item.evidence == evidence for item in report.items)
    )


async def is_gone(pid: int, within: float = 5.0) -> bool:
    deadline = time.monotonic() + within
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        await asyncio.sleep(0.05)
    return False


async def test_runner_returns_the_child_report_for_auto_items() -> None:
    report = await make_runner(echo_child()).run(SITE_URL, CHECKLIST)

    assert report.reachable
    assert [(item.id, item.passed, item.evidence) for item in report.items] == [
        ("loads", True, SITE_URL),
        ("brand", True, SITE_URL),
    ]


async def test_child_gets_a_scrubbed_environment_and_a_driver_heap_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-secret")
    monkeypatch.setenv("JWT_SECRET_KEY", "jwt-secret")
    probe = (
        "str(sorted({'ANTHROPIC_API_KEY', 'JWT_SECRET_KEY'} & set(os.environ)))"
        " + ' ' + os.environ.get('NODE_OPTIONS', '')"
    )

    report = await make_runner(echo_child(probe)).run(SITE_URL, CHECKLIST)

    assert report.items[0].evidence == "[] --max-old-space-size=256"


@pytest.mark.parametrize("own_session", [False, True], ids=["same-group", "detached"])
async def test_timeout_kills_the_child_and_every_descendant(
    tmp_path: Path, own_session: bool
) -> None:
    # Playwright starts Chromium detached, in a session and process group of its own.
    pid_file = tmp_path / "grandchild.pid"
    child = fake_child(
        f"""
        import subprocess, sys, time
        sleeper = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)"],
            start_new_session={own_session},
        )
        open(sys.argv[1], "w").write(str(sleeper.pid))
        time.sleep(60)
        """,
        str(pid_file),
    )
    started: list[int] = []
    begun = time.monotonic()

    report = await make_runner(child, timeout_seconds=2.0, started=started).run(SITE_URL, CHECKLIST)

    assert time.monotonic() - begun < 8
    assert failed_with(report, TIMED_OUT)
    [child_pid] = started
    assert await is_gone(child_pid)
    assert await is_gone(int(pid_file.read_text()))


async def test_oversized_child_output_is_an_unavailable_checker_and_the_child_is_killed() -> None:
    child = fake_child(
        """
        import sys, time
        sys.stdout.write("x" * 200_000)
        sys.stdout.flush()
        time.sleep(60)
        """
    )
    started: list[int] = []
    begun = time.monotonic()

    with pytest.raises(CheckerUnavailable):
        await make_runner(child, started=started).run(SITE_URL, CHECKLIST)

    assert time.monotonic() - begun < 5
    assert await is_gone(started[0])


@pytest.mark.parametrize(
    "source",
    [
        "print('hello')",
        "import json; print(json.dumps({'reachable': 'maybe'}))",
        "import json; print(json.dumps({'reachable': True, 'lighthouse': None,"
        " 'items': [{'id': 'other', 'passed': True, 'evidence': ''}]}))",
        "import sys; sys.exit(1)",
        f"import sys; sys.exit({EXIT_BAD_REQUEST})",
        f"import sys; sys.exit({EXIT_UNAVAILABLE})",
    ],
)
async def test_invalid_child_results_mean_the_checker_is_unavailable(source: str) -> None:
    # Infrastructure faults are not the delivery's fault: they raise so the job retries.
    with pytest.raises(CheckerUnavailable):
        await make_runner(fake_child(source)).run(SITE_URL, CHECKLIST)


async def test_child_that_cannot_be_started_means_the_checker_is_unavailable(
    tmp_path: Path,
) -> None:
    missing = (str(tmp_path / "no-such-python"),)

    with pytest.raises(CheckerUnavailable):
        await make_runner(missing).run(SITE_URL, CHECKLIST)


async def test_check_that_crashed_on_the_page_is_a_failed_run() -> None:
    report = await make_runner(fake_child(f"import sys; sys.exit({EXIT_CHECK_CRASHED})")).run(
        SITE_URL, CHECKLIST
    )

    assert failed_with(report, CRASHED)


@pytest.mark.parametrize(
    "source",
    [
        f"import sys; sys.exit({EXIT_RESOURCE_LIMIT})",
        "import os, signal; os.kill(os.getpid(), signal.SIGKILL)",
    ],
)
async def test_resource_kills_are_reported_as_exceeded_limits(source: str) -> None:
    report = await make_runner(fake_child(source)).run(SITE_URL, CHECKLIST)

    assert failed_with(report, RESOURCE_LIMITS)


async def test_cancelling_the_check_kills_the_child() -> None:
    started: list[int] = []
    runner = make_runner(fake_child("import time; time.sleep(60)"), started=started)
    task = asyncio.create_task(runner.run(SITE_URL, CHECKLIST))
    while not started:
        await asyncio.sleep(0.05)

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert await is_gone(started[0])


async def test_at_most_two_checks_run_at_once() -> None:
    started: list[int] = []
    runner = make_runner(echo_child(delay=1.5), started=started)

    tasks = [asyncio.create_task(runner.run(SITE_URL, CHECKLIST)) for _ in range(3)]
    await asyncio.sleep(0.8)
    running_early = len(started)
    reports = await asyncio.gather(*tasks)

    assert running_early == 2
    assert len(started) == 3
    assert all(report.reachable for report in reports)


async def test_unsafe_url_never_starts_a_child() -> None:
    started: list[int] = []
    guard = UrlGuard(resolver=StubResolver.static({"site.example": ["10.0.0.5"]}))
    runner = CheckerRunner(guard, command=echo_child(), lighthouse=False, on_started=started.append)

    report = await runner.run(SITE_URL, CHECKLIST)

    assert failed_with(report, "url is not allowed")
    assert started == []


async def test_oversized_request_is_an_unavailable_checker_and_never_starts_a_child() -> None:
    started: list[int] = []
    huge = [
        ChecklistItem(
            id=f"item-{index}",
            description="x",
            kind=ChecklistKind.AUTO,
            scenario="page_has_text",
            args={"text": "t" * 500},
        )
        for index in range(200)
    ]

    with pytest.raises(CheckerUnavailable):
        await make_runner(echo_child(), started=started).run(SITE_URL, huge)

    assert started == []


async def test_child_rejects_a_malformed_request() -> None:
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        CHILD_MODULE,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        cwd=BACKEND_ROOT,
    )

    output, _ = await asyncio.wait_for(process.communicate(b"{not json"), timeout=30)

    assert process.returncode == EXIT_BAD_REQUEST
    assert output == b""


@pytest.mark.skipif(sys.platform != "linux", reason="RLIMIT_DATA is only enforced on Linux")
async def test_child_over_its_memory_cap_is_reported_as_exceeding_limits() -> None:
    child = fake_child(
        """
        from src.modules.delivery.checker_child import MemoryCap, abort_on_resource_limit
        MemoryCap(64).apply()
        try:
            blob = bytearray(512 * 1024 * 1024)
        except MemoryError:
            abort_on_resource_limit()
        """
    )

    report = await make_runner(child).run(SITE_URL, CHECKLIST)

    assert failed_with(report, RESOURCE_LIMITS)


# Stand-ins for the real child: CheckerRunner.run executes them as `python -c SOURCE ARGS`.
BROWSER_UNAVAILABLE_CHILD = """
import sys
from src.modules.delivery import checker_child
from src.modules.delivery.exceptions import BrowserUnavailable

async def no_browser(self, *args, **kwargs):
    raise BrowserUnavailable("Chromium could not start")

checker_child.AutoChecker.run = no_browser
sys.exit(checker_child.main())
"""
DRIVER_DIED_CHILD = """
import sys
from src.modules.delivery import checker_child

async def driver_died(self, *args, **kwargs):
    raise RuntimeError("Connection closed while reading from the driver")

checker_child.AutoChecker.run = driver_died
sys.exit(checker_child.main())
"""


async def test_real_child_maps_a_browser_that_cannot_start_to_an_unavailable_checker() -> None:
    with pytest.raises(CheckerUnavailable):
        await make_runner(fake_child(BROWSER_UNAVAILABLE_CHILD)).run(SITE_URL, CHECKLIST)


async def test_real_child_maps_a_crash_after_the_browser_started_to_a_failed_run() -> None:
    # A hostile page can kill the Node driver (its heap is capped); that is graded, not retried.
    report = await make_runner(fake_child(DRIVER_DIED_CHILD)).run(SITE_URL, CHECKLIST)

    assert failed_with(report, CRASHED)


async def test_self_check_passes_when_the_child_starts_chromium(
    caplog: pytest.LogCaptureFixture,
) -> None:
    runner = make_runner(fake_child("import sys; sys.exit(0)"))

    with caplog.at_level(logging.INFO):
        assert await runner.self_check() is True

    assert not [record for record in caplog.records if record.levelno >= logging.ERROR]


async def test_self_check_tells_the_child_to_launch_without_the_sandbox_when_configured(
    tmp_path: Path,
) -> None:
    args_file = tmp_path / "args.txt"
    child = fake_child(
        "import sys; open(sys.argv[1], 'w').write(' '.join(sys.argv[2:]))", str(args_file)
    )
    runner = CheckerRunner(public_guard(), command=child, chromium_sandbox=False)

    assert await runner.self_check() is True
    assert args_file.read_text() == f"{SELF_CHECK_ARG} {NO_SANDBOX_ARG}"


@pytest.mark.parametrize(
    "command",
    [
        fake_child(f"import sys; sys.exit({EXIT_UNAVAILABLE})"),
        ("/nonexistent/python-for-the-checker",),
    ],
    ids=["chromium-cannot-start", "child-cannot-start"],
)
async def test_self_check_logs_critical_and_does_not_raise_when_chromium_cannot_start(
    command: tuple[str, ...], caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO):
        assert await make_runner(command).self_check() is False

    assert [record for record in caplog.records if record.levelno == logging.CRITICAL]


async def test_self_check_that_hangs_is_killed_and_reported(
    caplog: pytest.LogCaptureFixture,
) -> None:
    started: list[int] = []
    runner = make_runner(
        fake_child("import time; time.sleep(60)"), timeout_seconds=1.0, started=started
    )

    with caplog.at_level(logging.INFO):
        assert await runner.self_check() is False

    assert [record for record in caplog.records if record.levelno == logging.CRITICAL]
    assert await is_gone(started[0])
