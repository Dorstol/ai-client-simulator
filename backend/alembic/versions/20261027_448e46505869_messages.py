"""messages

Revision ID: 448e46505869
Revises: 26db8dfc95c3
Create Date: 2026-10-27 00:04:40.523570
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "448e46505869"
down_revision = "26db8dfc95c3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "messages",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.Enum("user", "client", "system", name="message_role"), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("deliver_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reply_to_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["order_id"], ["orders.id"], name=op.f("fk_messages_order_id_orders")
        ),
        sa.ForeignKeyConstraint(
            ["reply_to_id"], ["messages.id"], name=op.f("fk_messages_reply_to_id_messages")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_messages")),
        sa.UniqueConstraint("reply_to_id", name=op.f("uq_messages_reply_to_id")),
    )
    op.create_index(
        "ix_messages_order_id_deliver_at", "messages", ["order_id", "deliver_at"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_messages_order_id_deliver_at", table_name="messages")
    op.drop_table("messages")
    op.execute("DROP TYPE message_role")
