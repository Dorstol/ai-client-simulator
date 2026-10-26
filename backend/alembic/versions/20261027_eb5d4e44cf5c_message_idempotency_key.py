"""message idempotency key

Revision ID: eb5d4e44cf5c
Revises: 448e46505869
Create Date: 2026-10-27 00:22:22.709417
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "eb5d4e44cf5c"
down_revision = "448e46505869"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("messages", sa.Column("idempotency_key", sa.String(), nullable=True))
    op.create_unique_constraint(
        op.f("uq_messages_order_id"), "messages", ["order_id", "idempotency_key"]
    )


def downgrade() -> None:
    op.drop_constraint(op.f("uq_messages_order_id"), "messages", type_="unique")
    op.drop_column("messages", "idempotency_key")
