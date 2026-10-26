from __future__ import annotations

import pytest
from src.modules.orders.models import ALLOWED_TRANSITIONS, TERMINAL_STATUSES, OrderStatus


def test_terminal_statuses_have_no_transitions() -> None:
    for status in TERMINAL_STATUSES:
        assert ALLOWED_TRANSITIONS[status] == set()
    assert TERMINAL_STATUSES == {OrderStatus.REVIEWED, OrderStatus.FAILED, OrderStatus.EXPIRED}


def test_every_status_has_an_entry() -> None:
    assert set(ALLOWED_TRANSITIONS) == set(OrderStatus)


@pytest.mark.parametrize(
    ("source", "target"),
    [
        (OrderStatus.NEGOTIATING, OrderStatus.AGREED),
        (OrderStatus.AGREED, OrderStatus.NEGOTIATING),
        (OrderStatus.AGREED, OrderStatus.IN_PROGRESS),
        (OrderStatus.IN_PROGRESS, OrderStatus.DELIVERED),
        (OrderStatus.DELIVERED, OrderStatus.REVIEWED),
    ],
)
def test_ruled_transitions_are_allowed(source: OrderStatus, target: OrderStatus) -> None:
    assert target in ALLOWED_TRANSITIONS[source]
