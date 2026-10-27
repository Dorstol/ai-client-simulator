from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from src.core.config import settings
from src.modules.notifications.exceptions import EmailSendFailed
from src.modules.notifications.models import NotificationKind
from src.modules.notifications.repository import NotificationRepository
from src.modules.notifications.service import NotificationService
from src.modules.notifications.templates import CLIENT_MESSAGE, DEADLINE_REMINDER
from src.modules.orders.models import OrderStatus
from src.modules.profiles.service import ProfileService

from tests.unit.notifications.conftest import (
    MakeOrder,
    SetLocale,
    claim_count,
    create_user_without_profile,
    opt_out,
)

KEY = "notify_msg:1"


async def test_email_is_sent_once_per_dedupe_key(
    notification_service: NotificationService,
    sender: AsyncMock,
    make_order: MakeOrder,
    db_session: AsyncSession,
) -> None:
    order = await make_order()

    first = await notification_service.notify(
        order.user_id, NotificationKind.CLIENT_MESSAGE, order.id, dedupe_key=KEY
    )
    second = await notification_service.notify(
        order.user_id, NotificationKind.CLIENT_MESSAGE, order.id, dedupe_key=KEY
    )

    assert (first, second) == (True, False)
    sender.send.assert_awaited_once()
    assert sender.send.await_args.args[0] == "ada@example.com"
    assert await claim_count(db_session) == 1


async def test_opted_out_user_gets_no_email(
    notification_service: NotificationService,
    sender: AsyncMock,
    profile_service: ProfileService,
    make_order: MakeOrder,
    db_session: AsyncSession,
) -> None:
    order = await make_order()
    await opt_out(profile_service, order.user_id)

    sent = await notification_service.notify(
        order.user_id, NotificationKind.CLIENT_MESSAGE, order.id, dedupe_key=KEY
    )

    assert sent is False
    sender.send.assert_not_awaited()
    assert await claim_count(db_session) == 0


async def test_user_without_profile_gets_no_email_and_no_claim(
    notification_service: NotificationService,
    sender: AsyncMock,
    make_order: MakeOrder,
    db_session: AsyncSession,
) -> None:
    order = await make_order()
    stranger = await create_user_without_profile(db_session)

    sent = await notification_service.notify(
        stranger, NotificationKind.CLIENT_MESSAGE, order.id, dedupe_key=KEY
    )

    assert sent is False
    sender.send.assert_not_awaited()
    assert await claim_count(db_session) == 0


@pytest.mark.parametrize("locale", ["ru", "en", "es", "pt"])
@pytest.mark.parametrize(
    ("kind", "templates"),
    [
        (NotificationKind.CLIENT_MESSAGE, CLIENT_MESSAGE),
        (NotificationKind.DEADLINE_REMINDER, DEADLINE_REMINDER),
    ],
)
async def test_subject_is_localized_to_user_locale(
    notification_service: NotificationService,
    sender: AsyncMock,
    make_order: MakeOrder,
    set_locale: SetLocale,
    locale: str,
    kind: NotificationKind,
    templates: dict[str, tuple[str, str]],
) -> None:
    order = await make_order(OrderStatus.IN_PROGRESS)
    await set_locale(locale)

    await notification_service.notify(order.user_id, kind, order.id, dedupe_key=KEY)

    subject = sender.send.await_args.args[1]
    assert subject == templates[locale][0]
    assert len({template[0] for template in templates.values()}) == 4


async def test_unknown_locale_falls_back_to_english(
    notification_service: NotificationService,
    sender: AsyncMock,
    make_order: MakeOrder,
    set_locale: SetLocale,
) -> None:
    order = await make_order()
    await set_locale("de")

    await notification_service.notify(
        order.user_id, NotificationKind.CLIENT_MESSAGE, order.id, dedupe_key=KEY
    )

    assert sender.send.await_args.args[1] == CLIENT_MESSAGE["en"][0]
    assert f"{settings.frontend_url}/en/orders/{order.id}" in sender.send.await_args.args[2]


async def test_body_has_client_name_and_localized_order_link(
    notification_service: NotificationService,
    sender: AsyncMock,
    make_order: MakeOrder,
    set_locale: SetLocale,
) -> None:
    order = await make_order()
    await set_locale("pt")

    await notification_service.notify(
        order.user_id, NotificationKind.CLIENT_MESSAGE, order.id, dedupe_key=KEY
    )

    body = sender.send.await_args.args[2]
    assert order.client_name in body
    assert f"{settings.frontend_url}/pt/orders/{order.id}" in body


async def test_reminder_body_has_deadline_in_utc(
    notification_service: NotificationService, sender: AsyncMock, make_order: MakeOrder
) -> None:
    order = await make_order(OrderStatus.IN_PROGRESS)
    assert order.deadline_at is not None

    await notification_service.notify(
        order.user_id, NotificationKind.DEADLINE_REMINDER, order.id, dedupe_key="r:1"
    )

    assert order.deadline_at.strftime("%Y-%m-%d %H:%M UTC") in sender.send.await_args.args[2]


async def test_send_failure_releases_claim_and_retry_sends_once(
    notification_service: NotificationService,
    sender: AsyncMock,
    make_order: MakeOrder,
    db_session: AsyncSession,
) -> None:
    order = await make_order()
    sender.send.side_effect = [EmailSendFailed(), None]

    with pytest.raises(EmailSendFailed):
        await notification_service.notify(
            order.user_id, NotificationKind.CLIENT_MESSAGE, order.id, dedupe_key=KEY
        )
    assert await claim_count(db_session) == 0

    retried = await notification_service.notify(
        order.user_id, NotificationKind.CLIENT_MESSAGE, order.id, dedupe_key=KEY
    )

    assert retried is True
    assert sender.send.await_count == 2
    assert await claim_count(db_session) == 1


async def test_claim_taken_by_another_worker_means_no_send(
    notification_service: NotificationService,
    notification_repo: NotificationRepository,
    sender: AsyncMock,
    make_order: MakeOrder,
    db_session: AsyncSession,
) -> None:
    order = await make_order()
    assert await notification_repo.claim(
        order.user_id, order.id, NotificationKind.CLIENT_MESSAGE, KEY
    )
    await db_session.commit()

    sent = await notification_service.notify(
        order.user_id, NotificationKind.CLIENT_MESSAGE, order.id, dedupe_key=KEY
    )

    assert sent is False
    sender.send.assert_not_awaited()


async def test_claim_is_unique_per_key(
    notification_repo: NotificationRepository, make_order: MakeOrder
) -> None:
    order = await make_order()
    first = await notification_repo.claim(
        order.user_id, order.id, NotificationKind.CLIENT_MESSAGE, "k"
    )
    second = await notification_repo.claim(
        order.user_id, order.id, NotificationKind.DEADLINE_REMINDER, "k"
    )

    assert (first, second) == (True, False)
