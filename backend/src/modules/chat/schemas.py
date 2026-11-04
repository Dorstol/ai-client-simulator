from __future__ import annotations

import uuid
from datetime import datetime

from src.core.schemas import BaseSchema
from src.modules.chat.models import MessageRole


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
    text: str


class MessageResponse(BaseSchema):
    id: uuid.UUID
    role: MessageRole
    content: str
    deliver_at: datetime
