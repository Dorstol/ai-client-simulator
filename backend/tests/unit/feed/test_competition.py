from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from src.modules.feed.competition import CompetitionSimulator

NOW = datetime(2026, 10, 26, 12, 0, tzinfo=UTC)
SEED = "user:order:2026-10-26"


def test_simulation_is_deterministic_for_same_seed_and_day() -> None:
    simulator = CompetitionSimulator()

    first = simulator.simulate(SEED, 10000, NOW)
    second = simulator.simulate(SEED, 10000, NOW + timedelta(hours=3))

    assert first.model_copy(update={"client_waiting_until": None}) == second.model_copy(
        update={"client_waiting_until": None}
    )
    assert simulator.simulate(SEED, 10000, NOW) == first


def test_different_seeds_produce_varied_results() -> None:
    simulator = CompetitionSimulator()

    results = {simulator.simulate(f"seed-{i}", 10000, NOW).response_count for i in range(50)}

    assert len(results) > 3


def test_lowest_bid_is_below_budget_and_above_zero() -> None:
    simulator = CompetitionSimulator()

    for i in range(200):
        budget = 5000 + i * 37
        competition = simulator.simulate(f"{uuid.uuid4()}:{i}", budget, NOW)
        assert 1 <= competition.lowest_bid_cents < budget
        assert 0.35 * budget < competition.lowest_bid_cents < 0.80 * budget


def test_other_fields_stay_in_documented_ranges() -> None:
    simulator = CompetitionSimulator()
    waiting = online = 0

    for i in range(400):
        competition = simulator.simulate(f"s{i}", 10000, NOW)
        assert 2 <= competition.response_count <= 14
        assert 0 <= competition.viewers_now <= 6
        online += competition.client_online
        if competition.client_waiting_until is not None:
            waiting += 1
            assert competition.client_waiting_until.tzinfo is not None
            assert (
                timedelta(hours=6) <= competition.client_waiting_until - NOW <= timedelta(hours=36)
            )

    assert 0.3 < online / 400 < 0.5
    assert 0.2 < waiting / 400 < 0.4


def test_posted_at_is_between_ten_minutes_and_thirty_hours_ago() -> None:
    simulator = CompetitionSimulator()

    for i in range(100):
        posted = simulator.posted_at(f"s{i}", NOW)
        assert NOW - timedelta(hours=30) <= posted <= NOW - timedelta(minutes=10)

    assert simulator.posted_at(SEED, NOW) == simulator.posted_at(SEED, NOW)
