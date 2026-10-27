from __future__ import annotations

import uuid

from beartype import beartype
from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.notifications.models import Notification, NotificationKind


@beartype
class NotificationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def claim(
        self, user_id: uuid.UUID, order_id: uuid.UUID, kind: NotificationKind, dedupe_key: str
    ) -> bool:
        """Returns False when another run already holds the claim for this key."""
        statement = (
            insert(Notification)
            .values(user_id=user_id, order_id=order_id, kind=kind, dedupe_key=dedupe_key)
            .on_conflict_do_nothing(index_elements=[Notification.dedupe_key])
            .returning(Notification.id)
        )
        claimed = (await self.session.scalars(statement)).one_or_none()
        await self.session.flush()
        return claimed is not None

    async def release(self, dedupe_key: str) -> None:
        await self.session.execute(
            delete(Notification).where(Notification.dedupe_key == dedupe_key)
        )
        await self.session.flush()
