from __future__ import annotations

import uuid
from datetime import datetime

from src.core.schemas import BaseSchema
from src.modules.orders.models import FailReason, OrderStatus


class OrderCreate(BaseSchema):
    library_order_id: uuid.UUID


class OrderResponse(BaseSchema):
    id: uuid.UUID
    user_id: uuid.UUID
    library_order_id: uuid.UUID
    status: OrderStatus
    client_name: str
    title: str
    brief: str
    agreed_price_cents: int | None
    agreed_deadline_days: int | None
    agreed_scope: str | None
    deadline_at: datetime | None
    delivered_url: str | None
    repo_url: str | None
    declared_stack: list[str] | None
    delivered_at: datetime | None
    fail_reason: FailReason | None
    created_at: datetime
