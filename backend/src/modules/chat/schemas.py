from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import Field

from src.core.schemas import BaseSchema, CleanStr
from src.modules.chat.models import MessageRole

MAX_MESSAGE_CHARS = 1500


class AgreedTerms(BaseSchema):
    price_cents: int
    deadline_days: int
    scope: str


class ClientReply(BaseSchema):
    text: str
    delay_seconds: int
    agreed_terms: AgreedTerms | None


class ClientReplyJobInput(BaseSchema):
    order_id: uuid.UUID
    user_message_id: uuid.UUID
    user_id: uuid.UUID


class ApplyAgreedTermsJobInput(BaseSchema):
    order_id: uuid.UUID
    user_id: uuid.UUID
    message_id: uuid.UUID
    terms: AgreedTerms


class MessageCreate(BaseSchema):
    # Only bounds the body: the service trims the text and enforces MAX_MESSAGE_CHARS with its
    # own CHAT_MESSAGE_INVALID error.
    text: CleanStr = Field(max_length=2 * MAX_MESSAGE_CHARS)


class MessageResponse(BaseSchema):
    id: uuid.UUID
    role: MessageRole
    content: str
    deliver_at: datetime
