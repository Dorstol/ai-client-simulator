from __future__ import annotations

from collections import Counter

import pytest
from src.cli.library_sync import main
from src.modules.profiles.models import Grade

from tests.integration.library.conftest import FeedClient, SessionFactory


async def test_cli_syncs_the_shipped_library_idempotently(
    session_factory: SessionFactory, capsys: pytest.CaptureFixture[str]
) -> None:
    first = await main([], session_factory)
    first_output = capsys.readouterr().out
    second = await main([], session_factory)

    assert (first, second) == (0, 0)
    assert "inserted=8 updated=0 unchanged=0 deactivated=0" in first_output
    assert "inserted=0 updated=0 unchanged=8 deactivated=0" in capsys.readouterr().out


async def test_feed_shows_every_shipped_order_to_a_matching_junior_plus(
    session_factory: SessionFactory, feed_client: FeedClient
) -> None:
    await main([], session_factory)

    async with feed_client(Grade.JUNIOR_PLUS, ["html", "vue", "react"]) as client:
        response = await client.get("/api/v1/feed?limit=50")

    assert response.status_code == 200
    items = response.json()
    assert Counter(item["difficulty"] for item in items) == {"easy": 5, "medium": 3}
    for item in items:
        assert "{" not in item["title"] and "}" not in item["title"]
        assert item["description"] and not item["description"].endswith("…")


@pytest.mark.parametrize(
    ("grade", "stacks", "expected"),
    [
        (Grade.JUNIOR, ["html", "css"], {"easy": 5}),
        (Grade.JUNIOR, ["vue", "react"], {}),
        (Grade.JUNIOR_PLUS, ["vue"], {"medium": 2}),
        (Grade.JUNIOR_PLUS, ["react"], {"medium": 1}),
        (Grade.JUNIOR_PLUS, ["nuxt"], {"medium": 2}),
        (Grade.JUNIOR_PLUS, ["next"], {"medium": 1}),
    ],
)
async def test_feed_filters_shipped_orders_by_grade_and_stack(
    session_factory: SessionFactory,
    feed_client: FeedClient,
    grade: Grade,
    stacks: list[str],
    expected: dict[str, int],
) -> None:
    await main([], session_factory)

    async with feed_client(grade, stacks) as client:
        items = (await client.get("/api/v1/feed?limit=50")).json()

    assert Counter(item["difficulty"] for item in items) == expected
