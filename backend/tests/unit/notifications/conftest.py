# ruff: noqa: F401, F811
# pyright: reportUnusedImport=false
from __future__ import annotations

import uuid
from collections.abc import Callable, Coroutine
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from src.modules.notifications.email_sender import EmailSender
from src.modules.notifications.models import Notification
from src.modules.notifications.repository import NotificationRepository
from src.modules.notifications.service import NotificationService
from src.modules.orders.service import OrderService
from src.modules.profiles.models import Grade, Specialty
from src.modules.profiles.schemas import ProfileUpdate
from src.modules.profiles.service import ProfileService
from src.modules.users.models import User
from src.modules.users.repository import UserRepository
from src.modules.users.service import UserService

from tests.unit.lifecycle.conftest import (
    NOW,
    MakeOrder,
    chat_service,
    job_service,
    library_service,
    make_order,
    order_service,
    profile_service,
    user_id,
    user_service,
)

__all__ = ["NOW", "MakeOrder"]

type SetLocale = Callable[[str], Coroutine[None, None, None]]


@pytest.fixture
def sender() -> AsyncMock:
    return AsyncMock(spec=EmailSender)


@pytest.fixture
def notification_repo(db_session: AsyncSession) -> NotificationRepository:
    return NotificationRepository(db_session)


@pytest.fixture
def notification_service(
    db_session: AsyncSession,
    notification_repo: NotificationRepository,
    user_service: UserService,
    profile_service: ProfileService,
    order_service: OrderService,
    sender: AsyncMock,
) -> NotificationService:
    return NotificationService(
        db_session, notification_repo, user_service, profile_service, order_service, sender
    )


@pytest.fixture
def set_locale(db_session: AsyncSession, user_id: uuid.UUID) -> SetLocale:
    async def _set(locale: str) -> None:
        user = await db_session.get(User, user_id)
        assert user is not None
        user.locale = locale
        await db_session.flush()

    return _set


async def claim_count(db_session: AsyncSession) -> int:
    return int(await db_session.scalar(select(func.count()).select_from(Notification)) or 0)


async def create_user_without_profile(db_session: AsyncSession) -> uuid.UUID:
    user = await UserRepository(db_session).upsert_by_email("noprofile@example.com", "N", None, "g")
    return user.id


async def opt_out(profile_service: ProfileService, user_id: uuid.UUID) -> None:
    await profile_service.upsert(
        user_id,
        ProfileUpdate(
            grade=Grade.JUNIOR,
            specialty=Specialty.WEB_DEVELOPER,
            stacks=["html"],
            email_notifications=False,
        ),
    )
