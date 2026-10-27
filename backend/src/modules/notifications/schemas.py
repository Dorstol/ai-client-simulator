from __future__ import annotations

import uuid

from src.core.schemas import BaseSchema


class NotifyClientMessageJobInput(BaseSchema):
    message_id: uuid.UUID
    order_id: uuid.UUID


class DeadlineReminderJobInput(BaseSchema):
    order_id: uuid.UUID
