from __future__ import annotations

import math
from datetime import datetime

from beartype import beartype

from src.core.schemas import BaseSchema
from src.modules.delivery.schemas import CheckResult
from src.modules.orders.models import FailReason

CHECKLIST_WEIGHT = 50
COMMUNICATION_WEIGHT = 30
DEADLINE_WEIGHT = 20
MAX_COMMUNICATION_SCORE = 100
SECONDS_PER_HOUR = 3600


class GradeInputs(BaseSchema):
    checklist_results: list[CheckResult]
    delivered_at: datetime
    deadline_at: datetime
    stack_ok: bool
    communication_score: int


class Grade(BaseSchema):
    total: int
    checklist: int
    communication: int
    deadline: int
    fail_reason: FailReason | None


def _checklist_points(results: list[CheckResult]) -> int:
    if not results:
        return 0
    passed = sum(1 for result in results if result.passed)
    # Integer round-half-up of CHECKLIST_WEIGHT * passed / total.
    return (2 * CHECKLIST_WEIGHT * passed + len(results)) // (2 * len(results))


def _communication_points(score: int) -> int:
    clamped = min(max(score, 0), MAX_COMMUNICATION_SCORE)
    return (2 * COMMUNICATION_WEIGHT * clamped + MAX_COMMUNICATION_SCORE) // (
        2 * MAX_COMMUNICATION_SCORE
    )


def _deadline_points(delivered_at: datetime, deadline_at: datetime, grace_hours: int) -> int:
    late_seconds = math.ceil((delivered_at - deadline_at).total_seconds())
    if late_seconds <= 0:
        return DEADLINE_WEIGHT
    grace_seconds = grace_hours * SECONDS_PER_HOUR
    if late_seconds >= grace_seconds:
        return 0
    # Floored, so even one second of lateness costs a point.
    return DEADLINE_WEIGHT * (grace_seconds - late_seconds) // grace_seconds


@beartype
def grade(inputs: GradeInputs, *, late_grace_hours: int) -> Grade:
    checklist = _checklist_points(inputs.checklist_results)
    communication = _communication_points(inputs.communication_score)
    deadline = _deadline_points(inputs.delivered_at, inputs.deadline_at, late_grace_hours)
    if not inputs.stack_ok:
        return Grade(
            total=0,
            checklist=checklist,
            communication=communication,
            deadline=deadline,
            fail_reason=FailReason.STACK_MISMATCH,
        )
    return Grade(
        total=checklist + communication + deadline,
        checklist=checklist,
        communication=communication,
        deadline=deadline,
        fail_reason=None,
    )
