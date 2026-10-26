from __future__ import annotations

import uuid

from src.core.schemas import BaseSchema


class LifecycleJobInput(BaseSchema):
    order_id: uuid.UUID
