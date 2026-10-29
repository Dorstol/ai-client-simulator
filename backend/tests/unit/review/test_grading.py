from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from src.modules.delivery.schemas import CheckResult
from src.modules.orders.models import FailReason
from src.modules.review.grading import GradeInputs, grade

DEADLINE = datetime(2026, 10, 30, 12, 0, tzinfo=UTC)
GRACE_HOURS = 48


def results(passed: int, total: int) -> list[CheckResult]:
    return [CheckResult(id=f"c{i}", passed=i < passed, evidence="") for i in range(total)]


def inputs(
    *,
    delivered_at: datetime = DEADLINE,
    passed: int = 4,
    total: int = 4,
    stack_ok: bool = True,
    communication_score: int = 100,
) -> GradeInputs:
    return GradeInputs(
        checklist_results=results(passed, total),
        delivered_at=delivered_at,
        deadline_at=DEADLINE,
        stack_ok=stack_ok,
        communication_score=communication_score,
    )


def test_delivery_exactly_at_deadline_gets_full_deadline_points() -> None:
    assert grade(inputs(delivered_at=DEADLINE), late_grace_hours=GRACE_HOURS).deadline == 20


def test_early_delivery_gets_full_deadline_points() -> None:
    early = DEADLINE - timedelta(days=3)
    assert grade(inputs(delivered_at=early), late_grace_hours=GRACE_HOURS).deadline == 20


def test_delivery_one_second_late_loses_points() -> None:
    late = DEADLINE + timedelta(seconds=1)
    assert grade(inputs(delivered_at=late), late_grace_hours=GRACE_HOURS).deadline < 20


def test_delivery_halfway_through_grace_gets_half_points() -> None:
    late = DEADLINE + timedelta(hours=GRACE_HOURS / 2)
    assert grade(inputs(delivered_at=late), late_grace_hours=GRACE_HOURS).deadline == 10


def test_delivery_at_end_of_grace_gets_zero_deadline_points() -> None:
    late = DEADLINE + timedelta(hours=GRACE_HOURS)
    assert grade(inputs(delivered_at=late), late_grace_hours=GRACE_HOURS).deadline == 0


def test_delivery_after_grace_gets_zero_deadline_points() -> None:
    late = DEADLINE + timedelta(hours=GRACE_HOURS, seconds=5)
    assert grade(inputs(delivered_at=late), late_grace_hours=GRACE_HOURS).deadline == 0


def test_zero_grace_makes_any_lateness_cost_everything() -> None:
    late = DEADLINE + timedelta(seconds=1)
    assert grade(inputs(delivered_at=late), late_grace_hours=0).deadline == 0


def test_stack_mismatch_zeroes_total_and_sets_fail_reason() -> None:
    result = grade(inputs(stack_ok=False), late_grace_hours=GRACE_HOURS)
    assert result.total == 0
    assert result.fail_reason is FailReason.STACK_MISMATCH


def test_weights_sum_to_100_for_perfect_run() -> None:
    result = grade(inputs(), late_grace_hours=GRACE_HOURS)
    assert (result.checklist, result.communication, result.deadline) == (50, 30, 20)
    assert result.total == 100
    assert result.fail_reason is None


@pytest.mark.parametrize(
    ("passed", "total", "expected"), [(0, 4, 0), (1, 4, 13), (2, 4, 25), (3, 3, 50), (0, 0, 0)]
)
def test_checklist_points_follow_pass_ratio(passed: int, total: int, expected: int) -> None:
    result = grade(inputs(passed=passed, total=total), late_grace_hours=GRACE_HOURS)
    assert result.checklist == expected


@pytest.mark.parametrize(("score", "expected"), [(0, 0), (50, 15), (100, 30), (150, 30), (-5, 0)])
def test_communication_points_scale_and_clamp(score: int, expected: int) -> None:
    result = grade(inputs(communication_score=score), late_grace_hours=GRACE_HOURS)
    assert result.communication == expected
