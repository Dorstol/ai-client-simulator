"""One delivery check, run by CheckerRunner as `python -m src.modules.delivery.checker_child`.

The process is expendable: it reads one CheckerRequest on stdin, drives the browser, writes one
AutoCheckReport on stdout and exits. Whatever a hostile page makes Playwright copy into this
process stays here; the runner kills the whole process group when it is done.
"""

from __future__ import annotations

import asyncio
import os
import resource
import sys
from typing import NoReturn

from beartype import beartype
from pydantic import ValidationError

from src.modules.delivery.auto_checker import DEFAULT_LIGHTHOUSE, AutoChecker
from src.modules.delivery.checker_protocol import (
    EXIT_BAD_REQUEST,
    EXIT_CHECK_CRASHED,
    EXIT_OK,
    EXIT_RESOURCE_LIMIT,
    EXIT_UNAVAILABLE,
    MAX_DRIVER_MESSAGE_BYTES,
    MAX_REQUEST_BYTES,
    NO_SANDBOX_ARG,
    SELF_CHECK_ARG,
)
from src.modules.delivery.exceptions import BrowserUnavailable
from src.modules.delivery.schemas import CheckerRequest
from src.modules.delivery.transport_guard import (
    TransportGuardUnavailable,
    install_transport_guard,
)

OOM_SCORE_ADJ_PATH = "/proc/self/oom_score_adj"
MIB = 1024 * 1024


@beartype
def abort_on_resource_limit() -> NoReturn:
    # No cleanup on purpose: the runner kills the process group and reports the limit.
    os._exit(EXIT_RESOURCE_LIMIT)


@beartype
def prefer_for_oom_kill() -> None:
    """Linux: make this process (and the driver and Chromium it starts, which inherit the value)
    the first thing the kernel OOM killer picks, ahead of the worker. Elsewhere a no-op."""
    try:
        with open(OOM_SCORE_ADJ_PATH, "w") as score:
            score.write("1000")
    except OSError:
        pass


@beartype
class MemoryCap:
    """Caps the data segment (heap and private writable mappings) of this Python process.

    Enforced on Linux only; macOS accepts but ignores the limit, so there it is a no-op. It is
    applied after Playwright's Node driver and Chromium have started, because rlimits are
    inherited and V8 reserves large ranges at startup; those processes are bounded by their own
    flags, the runner's timeout and the process-group kill instead. Only the soft limit is
    lowered, so lift() can restore it before Lighthouse is started.
    """

    def __init__(self, limit_mb: int) -> None:
        self._limit_bytes = limit_mb * MIB
        self._saved: tuple[int, int] | None = None

    def apply(self) -> None:
        if sys.platform != "linux" or self._saved is not None:
            return
        soft, hard = resource.getrlimit(resource.RLIMIT_DATA)
        limit = self._limit_bytes
        if hard != resource.RLIM_INFINITY:
            limit = min(limit, hard)
        resource.setrlimit(resource.RLIMIT_DATA, (limit, hard))
        self._saved = (soft, hard)

    def lift(self) -> None:
        if self._saved is None:
            return
        resource.setrlimit(resource.RLIMIT_DATA, self._saved)
        self._saved = None


def _claim_stdout() -> int:
    # Keep the result pipe private and send anything else printed to stdout to stderr.
    result_fd = os.dup(sys.stdout.fileno())
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    return result_fd


def _write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        view = view[os.write(fd, view) :]
    os.close(fd)


@beartype
def self_check(*, chromium_sandbox: bool) -> int:
    """Start and close Chromium the way a check does, without opening any page."""
    try:
        install_transport_guard(MAX_DRIVER_MESSAGE_BYTES, abort_on_resource_limit)
        asyncio.run(AutoChecker(lighthouse=None, chromium_sandbox=chromium_sandbox).self_check())
    except (TransportGuardUnavailable, BrowserUnavailable):
        return EXIT_UNAVAILABLE
    return EXIT_OK


@beartype
def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    prefer_for_oom_kill()
    if SELF_CHECK_ARG in args:
        return self_check(chromium_sandbox=NO_SANDBOX_ARG not in args)
    result_fd = _claim_stdout()
    raw = sys.stdin.buffer.read(MAX_REQUEST_BYTES + 1)
    if len(raw) > MAX_REQUEST_BYTES:
        return EXIT_BAD_REQUEST
    try:
        request = CheckerRequest.model_validate_json(raw)
    except ValidationError:
        return EXIT_BAD_REQUEST
    try:
        install_transport_guard(MAX_DRIVER_MESSAGE_BYTES, abort_on_resource_limit)
    except TransportGuardUnavailable:
        return EXIT_UNAVAILABLE
    cap = MemoryCap(request.memory_limit_mb)
    checker = AutoChecker(
        lighthouse=DEFAULT_LIGHTHOUSE if request.lighthouse else None,
        budget_seconds=request.budget_seconds,
        step_seconds=request.step_seconds,
        chromium_sandbox=request.chromium_sandbox,
        on_browser_started=cap.apply,
        on_browser_closed=cap.lift,
    )
    try:
        report = asyncio.run(
            checker.run(
                request.url,
                request.items,
                request.proxy_url,
                deadline_seconds=request.deadline_seconds,
            )
        )
    except MemoryError:
        abort_on_resource_limit()
    except BrowserUnavailable:
        return EXIT_UNAVAILABLE
    except Exception:
        # For example the Node driver dying at its heap limit; stderr is discarded by design.
        return EXIT_CHECK_CRASHED
    _write_all(result_fd, report.model_dump_json().encode())
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
