from __future__ import annotations

import uuid

import pytest
from src.modules.feed.exceptions import FeedProfileRequired
from src.modules.feed.schemas import FeedFilters
from src.modules.feed.service import FeedService
from src.modules.library.models import Difficulty
from src.modules.orders.brief_renderer import BriefRenderer, order_seed
from src.modules.orders.service import OrderService
from src.modules.profiles.models import Grade

from tests.unit.feed.conftest import NOW, MakeEntry, MakeProfiledUser

NO_FILTERS = FeedFilters()


async def slugs_of(
    feed_service: FeedService, user_id: uuid.UUID, filters: FeedFilters = NO_FILTERS, **kwargs: int
) -> set[uuid.UUID]:
    return {
        i.library_order_id
        for i in await feed_service.list_for_user(user_id, filters, now=NOW, **kwargs)
    }


async def test_junior_does_not_see_medium_orders(
    feed_service: FeedService, make_user: MakeProfiledUser, make_entry: MakeEntry
) -> None:
    junior = await make_user("j@example.com", grade=Grade.JUNIOR)
    easy = await make_entry("easy")
    await make_entry("medium", difficulty=Difficulty.MEDIUM)

    assert await slugs_of(feed_service, junior) == {easy.id}


async def test_junior_plus_sees_easy_and_medium(
    feed_service: FeedService, user_id: uuid.UUID, make_entry: MakeEntry
) -> None:
    easy = await make_entry("easy")
    medium = await make_entry("medium", difficulty=Difficulty.MEDIUM)

    assert await slugs_of(feed_service, user_id) == {easy.id, medium.id}


async def test_orders_without_stack_overlap_are_hidden(
    feed_service: FeedService, user_id: uuid.UUID, make_entry: MakeEntry
) -> None:
    match = await make_entry("match", stacks=["go", "html"])
    await make_entry("other", stacks=["rust"])

    assert await slugs_of(feed_service, user_id) == {match.id}


async def test_orders_of_other_specialty_and_inactive_are_hidden(
    feed_service: FeedService, user_id: uuid.UUID, make_entry: MakeEntry
) -> None:
    visible = await make_entry("visible")
    await make_entry("designer", specialty="designer")
    await make_entry("inactive", active=False)

    assert await slugs_of(feed_service, user_id) == {visible.id}


async def test_taken_orders_are_excluded(
    feed_service: FeedService,
    order_service: OrderService,
    user_id: uuid.UUID,
    make_entry: MakeEntry,
) -> None:
    taken = await make_entry("taken")
    free = await make_entry("free")
    await order_service.apply(user_id, taken.id, now=NOW)

    assert await slugs_of(feed_service, user_id) == {free.id}


async def test_empty_library_returns_empty_list(
    feed_service: FeedService, user_id: uuid.UUID
) -> None:
    assert await feed_service.list_for_user(user_id, NO_FILTERS, now=NOW) == []


async def test_all_orders_taken_returns_empty_list(
    feed_service: FeedService,
    order_service: OrderService,
    user_id: uuid.UUID,
    make_entry: MakeEntry,
) -> None:
    for slug in ("a", "b"):
        await order_service.apply(user_id, (await make_entry(slug)).id, now=NOW)

    assert await feed_service.list_for_user(user_id, NO_FILTERS, now=NOW) == []


async def test_user_without_profile_raises_feed_profile_required(
    feed_service: FeedService, make_user: MakeProfiledUser
) -> None:
    bare = await make_user("bare@example.com", grade=None)

    with pytest.raises(FeedProfileRequired):
        await feed_service.list_for_user(bare, NO_FILTERS, now=NOW)


async def test_filters_by_budget_and_deadline(
    feed_service: FeedService, user_id: uuid.UUID, make_entry: MakeEntry
) -> None:
    cheap = await make_entry("cheap", budget_min_cents=2000, budget_max_cents=4000, deadline_days=2)
    mid = await make_entry("mid", budget_min_cents=5000, budget_max_cents=9000, deadline_days=7)
    rich = await make_entry(
        "rich", budget_min_cents=20000, budget_max_cents=30000, deadline_days=14
    )

    overlap = FeedFilters(budget_min_cents=4000, budget_max_cents=6000)
    assert await slugs_of(feed_service, user_id, overlap) == {cheap.id, mid.id}
    assert await slugs_of(feed_service, user_id, FeedFilters(budget_min_cents=25000)) == {rich.id}
    assert await slugs_of(feed_service, user_id, FeedFilters(budget_max_cents=1999)) == set()
    assert await slugs_of(feed_service, user_id, FeedFilters(max_deadline_days=7)) == {
        cheap.id,
        mid.id,
    }


async def test_filters_by_stack_and_difficulty(
    feed_service: FeedService, user_id: uuid.UUID, make_entry: MakeEntry
) -> None:
    py = await make_entry("py", stacks=["python", "fastapi"])
    html = await make_entry("html", stacks=["html"], difficulty=Difficulty.MEDIUM)

    assert await slugs_of(feed_service, user_id, FeedFilters(stacks=["FastAPI", "go"])) == {py.id}
    assert await slugs_of(feed_service, user_id, FeedFilters(difficulty="medium")) == {html.id}


async def test_pagination_uses_limit_and_offset_over_stable_order(
    feed_service: FeedService, user_id: uuid.UUID, make_entry: MakeEntry
) -> None:
    for i in range(5):
        await make_entry(f"e{i}")
    full = await feed_service.list_for_user(user_id, NO_FILTERS, now=NOW)

    page = await feed_service.list_for_user(user_id, NO_FILTERS, now=NOW, limit=2, offset=1)

    assert [i.library_order_id for i in page] == [i.library_order_id for i in full[1:3]]


async def test_items_are_ordered_newest_first_then_by_library_id(
    feed_service: FeedService, user_id: uuid.UUID, make_entry: MakeEntry
) -> None:
    for i in range(8):
        await make_entry(f"e{i}")

    items = await feed_service.list_for_user(user_id, NO_FILTERS, now=NOW)

    keys = [(-i.posted_at.timestamp(), str(i.library_order_id)) for i in items]
    assert keys == sorted(keys)


async def test_feed_is_deterministic_across_calls(
    feed_service: FeedService, user_id: uuid.UUID, make_entry: MakeEntry
) -> None:
    for i in range(3):
        await make_entry(f"e{i}")

    first = await feed_service.list_for_user(user_id, NO_FILTERS, now=NOW)
    second = await feed_service.list_for_user(user_id, NO_FILTERS, now=NOW)

    assert first == second
    assert all(item.simulated is True for item in first)


async def test_preview_title_equals_title_the_order_gets_at_apply_time(
    feed_service: FeedService,
    order_service: OrderService,
    user_id: uuid.UUID,
    make_entry: MakeEntry,
) -> None:
    entry = await make_entry("preview")
    [item] = await feed_service.list_for_user(user_id, NO_FILTERS, now=NOW)

    order = await order_service.apply(user_id, entry.id, now=NOW)

    assert item.title == order.title
    assert order.brief.startswith(item.description.rstrip("."))
    assert item.title == BriefRenderer().render(
        entry.title_template, entry.placeholders, order_seed(user_id, entry.id)
    )


async def test_full_brief_in_the_feed_equals_the_brief_the_order_gets_at_apply_time(
    feed_service: FeedService,
    order_service: OrderService,
    make_user: MakeProfiledUser,
    make_entry: MakeEntry,
) -> None:
    entry = await make_entry("brief")
    # Several users, so the placeholder choice varies with the per-user seed.
    for email in ("a@example.com", "b@example.com", "c@example.com", "d@example.com"):
        user_id = await make_user(email=email)
        [item] = await feed_service.list_for_user(user_id, NO_FILTERS, now=NOW)

        order = await order_service.apply(user_id, entry.id, now=NOW)

        assert item.brief == order.brief
        assert item.brief.startswith(item.description)


async def test_description_is_first_sentence_capped_at_160_chars(
    feed_service: FeedService, user_id: uuid.UUID, make_entry: MakeEntry
) -> None:
    entry = await make_entry("long")
    entry.brief_template = "A" * 300 + ". Second."

    [item] = await feed_service.list_for_user(user_id, NO_FILTERS, now=NOW)

    assert len(item.description) == 160
    entry.brief_template = "Short one. Second."
    [short] = await feed_service.list_for_user(user_id, NO_FILTERS, now=NOW)
    assert short.description == "Short one."
