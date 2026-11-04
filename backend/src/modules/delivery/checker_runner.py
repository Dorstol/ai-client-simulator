"""The only entry point for delivery checks (Ruling 25): each check runs in a child process.

Playwright's client copies whatever the driver sends into the process that drives the browser
(error text, request bodies, frame names, call logs), and a hostile page controls the size of
all of it. That process is therefore an expendable child, never the worker:

- its own session and process group; when the check ends, times out, is cancelled or fails,
  that group and every process group descending from it (Chromium starts its own) get SIGKILL,
  so no Node driver or Chromium outlives the check;
- a scrubbed environment (no secrets) and a request of at most 64 KiB on stdin;
- one JSON report of at most 64 KiB read from stdout, and stderr is discarded;
- a page that times the check out, hits a resource limit or crashes the check after the browser
  opened it gets a failed report (graded); a checker that cannot run at all (no child, no
  Chromium, no transport guard, an anomalous result) raises CheckerUnavailable, so the review
  job retries instead of grading the delivery;
- inside the child: OOM-killer preference, a data-segment cap after start-up (Linux), a
  Playwright message-size guard, a 256 MB heap for the Node driver and for each page;
- at most CHECKER_MAX_CONCURRENCY children per worker process.

The EgressProxy and the URL guard stay in this process, so the proxy remains the only network
path of the child's browsers, and Lighthouse runs in the child (the parent only sees scores).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import signal
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import NamedTuple

from beartype import beartype
from pydantic import ValidationError

from src.core.config import settings
from src.modules.delivery.checker_protocol import (
    BUDGET_SECONDS,
    CHILD_MODULE,
    EXIT_CHECK_CRASHED,
    EXIT_OK,
    EXIT_RESOURCE_LIMIT,
    MAX_REQUEST_BYTES,
    MAX_RESULT_BYTES,
    NO_SANDBOX_ARG,
    SELF_CHECK_ARG,
    STEP_SECONDS,
)
from src.modules.delivery.egress_proxy import BlockedHook, BlockedRequests, EgressProxy
from src.modules.delivery.exceptions import CheckerUnavailable, UnsafeUrl
from src.modules.delivery.schemas import AutoCheckReport, CheckerRequest, CheckResult
from src.modules.delivery.url_guard import UrlGuard
from src.modules.library.schemas import ChecklistItem, ChecklistKind

logger = logging.getLogger(__name__)

BACKEND_ROOT = Path(__file__).resolve().parents[3]
CHILD_COMMAND = (sys.executable, "-m", CHILD_MODULE)
CHILD_ENV_KEYS = (
    "PATH",
    "HOME",
    "TMPDIR",
    "LANG",
    "LC_ALL",
    "XDG_CACHE_HOME",
    "PLAYWRIGHT_BROWSERS_PATH",
)
# Inherited by Playwright's Node driver; Lighthouse gets its own scrubbed environment.
DRIVER_NODE_OPTIONS = "--max-old-space-size=256"
# Time the child keeps for writing its report and exiting after its own deadline.
CHILD_EXIT_MARGIN_SECONDS = 5.0
REAP_SECONDS = 5.0
READ_CHUNK_BYTES = 16 * 1024

URL_NOT_ALLOWED = "url is not allowed"
TIMED_OUT = "checker timed out"
RESOURCE_LIMITS = "checker exceeded resource limits"
CRASHED = "checker crashed on this page"

# Process-wide, so the worker never runs more browsers than this at once (supersedes the
# Ruling 24 semaphore).
CHECKER_SLOTS = asyncio.Semaphore(settings.checker_max_concurrency)


class ProcessRow(NamedTuple):
    pid: int
    ppid: int
    pgid: int


def _failed(items: list[ChecklistItem], evidence: str) -> AutoCheckReport:
    return AutoCheckReport(
        reachable=False,
        items=[CheckResult(id=item.id, passed=False, evidence=evidence) for item in items],
        lighthouse=None,
    )


def _child_env() -> dict[str, str]:
    env = {key: value for key in CHILD_ENV_KEYS if (value := os.environ.get(key)) is not None}
    env["NODE_OPTIONS"] = DRIVER_NODE_OPTIONS
    return env


def _linux_process_table() -> list[ProcessRow]:
    rows: list[ProcessRow] = []
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        try:
            with open(f"/proc/{entry}/stat", "rb") as stat:
                data = stat.read()
        except OSError:
            continue
        # "pid (comm) state ppid pgrp ..."; comm may contain spaces and parentheses.
        fields = data[data.rindex(b")") + 2 :].split()
        rows.append(ProcessRow(int(entry), int(fields[1]), int(fields[2])))
    return rows


@beartype
async def process_table() -> list[ProcessRow]:
    """pid, parent pid and process group of every process (/proc on Linux, ps elsewhere)."""
    if sys.platform == "linux":
        return _linux_process_table()
    listing = await asyncio.create_subprocess_exec(
        "ps",
        "-A",
        "-o",
        "pid=,ppid=,pgid=",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    output, _ = await listing.communicate()
    return [
        ProcessRow(*(int(part) for part in line.split()))
        for line in output.decode().splitlines()
        if len(line.split()) == 3
    ]


@beartype
def descendant_groups(table: list[ProcessRow], root_group: int) -> set[int]:
    """Process groups of everything that descends from the root group's processes."""
    seen = {row.pid for row in table if row.pgid == root_group}
    groups = {root_group}
    changed = True
    while changed:
        changed = False
        for row in table:
            if row.ppid in seen and row.pid not in seen:
                seen.add(row.pid)
                groups.add(row.pgid)
                changed = True
    return groups


def _kill_group(pgid: int) -> None:
    if pgid <= 1 or pgid == os.getpgrp():
        return
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(pgid, signal.SIGKILL)


async def _kill_tree(root_group: int) -> None:
    # Playwright starts Chromium detached (its own session and group), so killing the child's
    # group alone would leave the browser running; find its group while the lineage is intact.
    try:
        groups = descendant_groups(await process_table(), root_group)
    except (OSError, ValueError):
        groups = {root_group}
    for group in groups:
        _kill_group(group)


async def _reap(process: asyncio.subprocess.Process) -> None:
    with contextlib.suppress(TimeoutError):
        async with asyncio.timeout(REAP_SECONDS):
            await process.wait()


async def _exchange(process: asyncio.subprocess.Process, request: bytes) -> bytes | None:
    """Send the request and read the report; None when the child writes more than allowed."""
    assert process.stdin is not None and process.stdout is not None
    with contextlib.suppress(BrokenPipeError, ConnectionResetError):
        process.stdin.write(request)
        await process.stdin.drain()
    process.stdin.close()
    output = bytearray()
    while chunk := await process.stdout.read(READ_CHUNK_BYTES):
        output += chunk
        if len(output) > MAX_RESULT_BYTES:
            return None
    return bytes(output)


@beartype
class CheckerRunner:
    def __init__(
        self,
        guard: UrlGuard,
        *,
        timeout_seconds: float = settings.checker_timeout_seconds,
        memory_limit_mb: int = settings.checker_memory_limit_mb,
        chromium_sandbox: bool = settings.checker_chromium_sandbox,
        budget_seconds: float = BUDGET_SECONDS,
        step_seconds: float = STEP_SECONDS,
        lighthouse: bool = True,
        on_blocked: BlockedHook | None = None,
        on_started: Callable[[int], None] | None = None,
        slots: asyncio.Semaphore = CHECKER_SLOTS,
        command: Sequence[str] = CHILD_COMMAND,
    ) -> None:
        self._guard = guard
        self._timeout_seconds = timeout_seconds
        self._memory_limit_mb = memory_limit_mb
        self._chromium_sandbox = chromium_sandbox
        self._budget_seconds = budget_seconds
        self._step_seconds = step_seconds
        self._lighthouse = lighthouse
        self._on_blocked = on_blocked
        self._on_started = on_started
        self._slots = slots
        self._command = tuple(command)

    async def run(self, url: str, checklist: list[ChecklistItem]) -> AutoCheckReport:
        """Check the auto items of a checklist.

        Raises CheckerUnavailable when the checker itself cannot run; cancellation kills the
        child before it propagates.
        """
        items = [item for item in checklist if item.kind is ChecklistKind.AUTO]
        guard = self._guard.with_stable_dns()
        try:
            await guard.validate(url)
        except UnsafeUrl:
            return _failed(items, URL_NOT_ALLOWED)
        blocked = BlockedRequests(self._on_blocked)
        try:
            async with self._slots, EgressProxy(guard, blocked=blocked) as proxy:
                return await self._run_child(url, items, proxy.url)
        except CheckerUnavailable:
            raise
        except Exception as error:
            logger.exception("Delivery check could not run")
            raise CheckerUnavailable(f"the check could not run: {error}") from error
        finally:
            if blocked.count:
                logger.warning(
                    "Blocked unsafe requests during a delivery check count=%d hosts=%s",
                    blocked.count,
                    sorted(blocked.hosts),
                )

    async def self_check(self) -> bool:
        """Start and close Chromium once, the way checks do. Logs CRITICAL and returns False
        when it cannot (reviews would then retry until it can); never raises."""
        args = [SELF_CHECK_ARG] if self._chromium_sandbox else [SELF_CHECK_ARG, NO_SANDBOX_ARG]
        try:
            process = await self._spawn(
                *args, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL
            )
            try:
                async with asyncio.timeout(self._timeout_seconds):
                    returncode = await process.wait()
            finally:
                await _kill_tree(process.pid)
                await _reap(process)
        except Exception:
            logger.critical(
                "Delivery checker self-check could not run; reviews will retry until it can",
                exc_info=True,
            )
            return False
        if returncode != EXIT_OK:
            logger.critical(
                "Chromium could not start for delivery checks code=%d sandbox=%s; reviews will "
                "retry until it can (install it with `playwright install --with-deps chromium` "
                "or check CHECKER_CHROMIUM_SANDBOX)",
                returncode,
                self._chromium_sandbox,
            )
            return False
        logger.info("Delivery checker self-check passed sandbox=%s", self._chromium_sandbox)
        return True

    async def _spawn(self, *args: str, stdin: int, stdout: int) -> asyncio.subprocess.Process:
        process = await asyncio.create_subprocess_exec(
            *self._command,
            *args,
            stdin=stdin,
            stdout=stdout,
            stderr=asyncio.subprocess.DEVNULL,
            cwd=BACKEND_ROOT,
            env=_child_env(),
            start_new_session=True,
        )
        if self._on_started is not None:
            self._on_started(process.pid)
        return process

    async def _run_child(
        self, url: str, items: list[ChecklistItem], proxy_url: str
    ) -> AutoCheckReport:
        request = (
            CheckerRequest(
                url=url,
                proxy_url=proxy_url,
                items=items,
                budget_seconds=self._budget_seconds,
                step_seconds=self._step_seconds,
                deadline_seconds=max(self._timeout_seconds - CHILD_EXIT_MARGIN_SECONDS, 1.0),
                chromium_sandbox=self._chromium_sandbox,
                memory_limit_mb=self._memory_limit_mb,
                lighthouse=self._lighthouse,
            )
            .model_dump_json()
            .encode()
        )
        if len(request) > MAX_REQUEST_BYTES:
            raise CheckerUnavailable(f"the check request is too large ({len(request)} bytes)")
        process = await self._spawn(stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
        try:
            async with asyncio.timeout(self._timeout_seconds):
                output = await _exchange(process, request)
                if output is None:
                    raise CheckerUnavailable(f"the child wrote over {MAX_RESULT_BYTES} bytes")
                returncode = await process.wait()
        except TimeoutError:
            logger.warning("Delivery check timed out after %ss", self._timeout_seconds)
            return _failed(items, TIMED_OUT)
        finally:
            # Also on success: the driver or Chromium may still be shutting down.
            await _kill_tree(process.pid)
            await _reap(process)
        return self._interpret(items, returncode, output)

    def _interpret(
        self, items: list[ChecklistItem], returncode: int, output: bytes
    ) -> AutoCheckReport:
        # SIGKILL that the runner did not send comes from the kernel OOM killer.
        if returncode in (EXIT_RESOURCE_LIMIT, -signal.SIGKILL):
            logger.warning("Delivery check exceeded its resource limits code=%d", returncode)
            return _failed(items, RESOURCE_LIMITS)
        if returncode == EXIT_CHECK_CRASHED:
            logger.warning("Delivery check crashed after the browser opened the page")
            return _failed(items, CRASHED)
        if returncode != EXIT_OK:
            raise CheckerUnavailable(f"the checker child exited with code {returncode}")
        try:
            report = AutoCheckReport.model_validate_json(output)
        except ValidationError as error:
            raise CheckerUnavailable("the checker child wrote an invalid report") from error
        if [result.id for result in report.items] != [item.id for item in items]:
            raise CheckerUnavailable("the checker child reported other items than requested")
        return report
