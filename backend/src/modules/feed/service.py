from __future__ import annotations

import re
import uuid
from datetime import datetime

from beartype import beartype

from src.modules.feed.competition import CompetitionSimulator
from src.modules.feed.exceptions import FeedProfileRequired
from src.modules.feed.schemas import FeedFilters, FeedItem
from src.modules.library.models import LibraryOrder
from src.modules.library.service import LibraryService
from src.modules.orders.brief_renderer import BriefRenderer, order_seed
from src.modules.orders.service import OrderService
from src.modules.profiles.service import ProfileService

VISIBLE_DIFFICULTIES = {
    "junior": {"easy"},
    "junior_plus": {"easy", "medium"},
}
DESCRIPTION_MAX_CHARS = 160
FIRST_SENTENCE = re.compile(r"(.+?[.!?])(?:\s|$)", re.DOTALL)


def _describe(brief: str) -> str:
    text = brief.strip()
    match = FIRST_SENTENCE.match(text)
    sentence = match.group(1) if match else text
    if len(sentence) > DESCRIPTION_MAX_CHARS:
        return sentence[: DESCRIPTION_MAX_CHARS - 1].rstrip() + "…"
    return sentence


def _matches(entry: LibraryOrder, filters: FeedFilters) -> bool:
    if filters.stacks and not set(filters.stacks) & set(entry.stacks):
        return False
    if filters.budget_min_cents is not None and entry.budget_max_cents < filters.budget_min_cents:
        return False
    if filters.budget_max_cents is not None and entry.budget_min_cents > filters.budget_max_cents:
        return False
    if filters.max_deadline_days is not None and entry.deadline_days > filters.max_deadline_days:
        return False
    return filters.difficulty is None or entry.difficulty.value == filters.difficulty


@beartype
class FeedService:
    def __init__(
        self,
        library_service: LibraryService,
        order_service: OrderService,
        profile_service: ProfileService,
        simulator: CompetitionSimulator | None = None,
        renderer: BriefRenderer | None = None,
    ) -> None:
        self.library_service = library_service
        self.order_service = order_service
        self.profile_service = profile_service
        self.simulator = simulator or CompetitionSimulator()
        self.renderer = renderer or BriefRenderer()

    async def list_for_user(
        self,
        user_id: uuid.UUID,
        filters: FeedFilters,
        *,
        now: datetime,
        limit: int = 20,
        offset: int = 0,
    ) -> list[FeedItem]:
        profile = await self.profile_service.get(user_id)
        if profile is None:
            raise FeedProfileRequired()
        taken = await self.order_service.taken_library_ids(user_id)
        difficulties = VISIBLE_DIFFICULTIES[profile.grade.value]
        profile_stacks = set(profile.stacks)
        normalized = FeedFilters(
            stacks=[s.strip().lower() for s in filters.stacks] if filters.stacks else None,
            budget_min_cents=filters.budget_min_cents,
            budget_max_cents=filters.budget_max_cents,
            max_deadline_days=filters.max_deadline_days,
            difficulty=filters.difficulty,
        )
        items = [
            self._build_item(user_id, entry, now)
            for entry in await self.library_service.list_active()
            if entry.id not in taken
            and entry.specialty == profile.specialty.value
            and entry.difficulty.value in difficulties
            and profile_stacks & set(entry.stacks)
            and _matches(entry, normalized)
        ]
        items.sort(key=lambda item: item.library_order_id)
        items.sort(key=lambda item: item.posted_at, reverse=True)
        return items[offset : offset + limit]

    def _build_item(self, user_id: uuid.UUID, entry: LibraryOrder, now: datetime) -> FeedItem:
        seed = order_seed(user_id, entry.id)
        competition_seed = f"{seed}:{now.date()}"
        budget = (entry.budget_min_cents + entry.budget_max_cents) // 2
        brief = self.renderer.render(entry.brief_template, entry.placeholders, seed)
        return FeedItem(
            library_order_id=entry.id,
            title=self.renderer.render(entry.title_template, entry.placeholders, seed),
            description=_describe(brief),
            brief=brief,
            stacks=entry.stacks,
            difficulty=entry.difficulty.value,
            budget_min_cents=entry.budget_min_cents,
            budget_max_cents=entry.budget_max_cents,
            deadline_days=entry.deadline_days,
            competition=self.simulator.simulate(competition_seed, budget, now),
            posted_at=self.simulator.posted_at(competition_seed, now),
        )
