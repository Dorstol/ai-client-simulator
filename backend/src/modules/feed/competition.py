from __future__ import annotations

import hashlib
from datetime import datetime, timedelta

from beartype import beartype

from src.core.schemas import BaseSchema


class Competition(BaseSchema):
    response_count: int
    lowest_bid_cents: int
    viewers_now: int
    client_online: bool
    client_waiting_until: datetime | None


def _unit(seed: str, key: str) -> float:
    digest = hashlib.sha256(f"{seed}:{key}".encode()).digest()
    return int.from_bytes(digest[:8], "big") / 2**64


@beartype
class CompetitionSimulator:
    def simulate(self, seed: str, budget_cents: int, now: datetime) -> Competition:
        # Open interval (0.35, 0.80) keeps the bid strictly inside the stated bounds.
        ratio = 0.355 + 0.44 * _unit(seed, "bid")
        waiting = _unit(seed, "waiting") < 0.3
        wait_minutes = 360 + int(_unit(seed, "wait_for") * 1801)
        return Competition(
            response_count=2 + int(_unit(seed, "responses") * 13),
            lowest_bid_cents=max(1, int(budget_cents * ratio)),
            viewers_now=int(_unit(seed, "viewers") * 7),
            client_online=_unit(seed, "online") < 0.4,
            client_waiting_until=now + timedelta(minutes=wait_minutes) if waiting else None,
        )

    def posted_at(self, seed: str, now: datetime) -> datetime:
        minutes_ago = 10 + int(_unit(seed, "posted") * 1791)
        return now - timedelta(minutes=minutes_ago)
