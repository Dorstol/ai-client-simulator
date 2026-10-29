"""The contract between CheckerRunner (worker process) and checker_child (one check)."""

from __future__ import annotations

CHILD_MODULE = "src.modules.delivery.checker_child"

# The request goes in on stdin and one JSON AutoCheckReport comes back on stdout.
MAX_REQUEST_BYTES = 64 * 1024
MAX_RESULT_BYTES = 64 * 1024
# Largest Playwright driver message the child accepts. Real messages for these checks are KBs;
# anything bigger is page-controlled data (error text, request bodies, frame names, call logs).
MAX_DRIVER_MESSAGE_BYTES = 4 * 1024 * 1024

# Defaults for one check: total browsing budget and the time allowed per scenario step.
BUDGET_SECONDS = 60.0
STEP_SECONDS = 10.0

EXIT_OK = 0
EXIT_RESOURCE_LIMIT = 3
EXIT_BAD_REQUEST = 4
EXIT_UNAVAILABLE = 5
