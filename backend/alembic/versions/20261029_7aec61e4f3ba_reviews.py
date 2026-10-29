"""reviews

Revision ID: 7aec61e4f3ba
Revises: e4a8469474b7
Create Date: 2026-10-29 16:05:42.796018
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "7aec61e4f3ba"
down_revision = "e4a8469474b7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "reviews",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("total", sa.Integer(), nullable=False),
        sa.Column("checklist", sa.Integer(), nullable=False),
        sa.Column("communication", sa.Integer(), nullable=False),
        sa.Column("deadline", sa.Integer(), nullable=False),
        # The fail_reason type already exists (orders); do not create it again.
        sa.Column(  # pyright: ignore[reportUnknownArgumentType]
            "fail_reason",
            postgresql.ENUM(
                "lost_to_competitor",
                "stack_mismatch",
                "expired",
                name="fail_reason",
                create_type=False,
            ),
            nullable=True,
        ),
        sa.Column("strengths", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("gaps", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("review_text", sa.Text(), nullable=False),
        sa.Column("report", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["order_id"], ["orders.id"], name=op.f("fk_reviews_order_id_orders")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reviews")),
        sa.UniqueConstraint("order_id", name=op.f("uq_reviews_order_id")),
    )


def downgrade() -> None:
    op.drop_table("reviews")
