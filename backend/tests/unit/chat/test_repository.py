from __future__ import annotations

import uuid
from datetime import timedelta

from src.modules.chat.models import Message, MessageRole
from src.modules.chat.repository import ChatRepository
from src.modules.orders.models import OrderStatus

from tests.unit.chat.conftest import NOW, MakeOrder


async def add_messages(chat_repo: ChatRepository, order_id: uuid.UUID, count: int) -> list[Message]:
    messages: list[Message] = []
    for index in range(count):
        at = NOW + timedelta(minutes=index)
        messages.append(
            await chat_repo.create(
                order_id=order_id,
                role=MessageRole.USER if index % 2 == 0 else MessageRole.CLIENT,
                content=f"message {index}",
                deliver_at=at,
                created_at=at,
            )
        )
    return messages


async def test_history_until_keeps_the_first_message_and_the_newest_ones(
    chat_repo: ChatRepository, make_order: MakeOrder
) -> None:
    order = await make_order(OrderStatus.NEGOTIATING)
    messages = await add_messages(chat_repo, order.id, 9)

    history = await chat_repo.history_until(messages[6], limit=3)

    assert [m.content for m in history] == ["message 0", "message 4", "message 5", "message 6"]


async def test_history_until_returns_everything_when_under_the_limit(
    chat_repo: ChatRepository, make_order: MakeOrder
) -> None:
    order = await make_order(OrderStatus.NEGOTIATING)
    messages = await add_messages(chat_repo, order.id, 4)

    history = await chat_repo.history_until(messages[3], limit=10)

    assert [m.id for m in history] == [m.id for m in messages]
