from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime

from src.modules.chat.dependencies import get_chat_service
from src.modules.chat.schemas import MessageCreate, MessageResponse
from src.modules.chat.service import ChatService
from src.modules.users.dependencies import require_user
from src.modules.users.models import User

router = APIRouter(prefix="/orders", tags=["chat"])


@router.get("/{order_id}/messages", response_model=list[MessageResponse])
async def list_messages(
    order_id: uuid.UUID,
    after: Annotated[
        AwareDatetime | None,
        Query(description="Only messages delivered strictly after this timezone-aware time"),
    ] = None,
    user: User = Depends(require_user),
    service: ChatService = Depends(get_chat_service),
) -> list[MessageResponse]:
    messages = await service.visible_messages(order_id, user.id, now=datetime.now(UTC), after=after)
    return [MessageResponse.model_validate(m) for m in messages]


@router.post("/{order_id}/messages", response_model=MessageResponse, status_code=201)
async def send_message(
    order_id: uuid.UUID,
    body: MessageCreate,
    user: User = Depends(require_user),
    service: ChatService = Depends(get_chat_service),
) -> MessageResponse:
    message = await service.send_user_message(order_id, user.id, body.text, now=datetime.now(UTC))
    return MessageResponse.model_validate(message)
