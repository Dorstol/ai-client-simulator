from __future__ import annotations

from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession
from src.modules.chat.models import MessageRole
from src.modules.chat.service import NOTIFY_CLIENT_MESSAGE_JOB, ChatService
from src.modules.orders.models import OrderStatus

from tests.unit.chat.conftest import NOW, MakeOrder, jobs_of_type


async def test_client_message_with_same_key_is_returned_not_duplicated(
    chat_service: ChatService, db_session: AsyncSession, make_order: MakeOrder
) -> None:
    order = await make_order(OrderStatus.IN_PROGRESS)

    first = await chat_service.post_client_message(
        order.id, "Check-in", now=NOW, idempotency_key="check_in"
    )
    second = await chat_service.post_client_message(
        order.id, "Check-in", now=NOW + timedelta(minutes=5), idempotency_key="check_in"
    )

    assert second.id == first.id
    transcript = await chat_service.transcript(order.id)
    assert [m.content for m in transcript] == ["Check-in"]
    assert len(await jobs_of_type(db_session, NOTIFY_CLIENT_MESSAGE_JOB)) == 1


async def test_client_messages_with_different_keys_are_both_stored(
    chat_service: ChatService, make_order: MakeOrder
) -> None:
    order = await make_order(OrderStatus.IN_PROGRESS)

    await chat_service.post_client_message(order.id, "A", now=NOW, idempotency_key="a")
    await chat_service.post_client_message(order.id, "B", now=NOW, idempotency_key="b")
    await chat_service.post_client_message(order.id, "C", now=NOW)
    await chat_service.post_client_message(order.id, "D", now=NOW)

    assert len(await chat_service.transcript(order.id)) == 4


async def test_system_message_is_idempotent_per_key(
    chat_service: ChatService, make_order: MakeOrder
) -> None:
    order = await make_order(OrderStatus.APPLIED)

    first = await chat_service.post_system_message(
        order.id, "The client chose another freelancer", now=NOW, idempotency_key="lost"
    )
    second = await chat_service.post_system_message(
        order.id, "The client chose another freelancer", now=NOW, idempotency_key="lost"
    )

    assert first.id == second.id
    assert first.role == MessageRole.SYSTEM
    assert first.deliver_at == NOW
    assert len(await chat_service.transcript(order.id)) == 1


async def test_last_user_message_at(chat_service: ChatService, make_order: MakeOrder) -> None:
    order = await make_order(OrderStatus.NEGOTIATING)
    assert await chat_service.last_user_message_at(order.id) is None

    await chat_service.send_user_message(order.id, order.user_id, "one", now=NOW)
    later = NOW + timedelta(hours=2)
    await chat_service.send_user_message(order.id, order.user_id, "two", now=later)
    await chat_service.post_client_message(order.id, "client", now=later + timedelta(hours=1))

    assert await chat_service.last_user_message_at(order.id) == later
