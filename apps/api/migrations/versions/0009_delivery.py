"""delivery charges: per-merchant settings and shared Steadfast rates

Revision ID: 0009_delivery
Revises: 0008_shop_settings
Create Date: 2026-12-25

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0009_delivery"
down_revision: Union[str, None] = "0008_shop_settings"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "delivery_settings",
        sa.Column(
            "merchant_id",
            sa.Integer(),
            sa.ForeignKey("merchants.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("mode", sa.String(length=12), server_default="custom", nullable=False),
        sa.Column("from_district", sa.String(length=80), server_default=sa.text("''"), nullable=False),
        sa.Column("weight_g", sa.Integer(), server_default="500", nullable=False),
        sa.Column("same_fee", sa.Integer(), server_default="60", nullable=False),
        sa.Column("other_fee", sa.Integer(), server_default="120", nullable=False),
        sa.Column(
            "special",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "fixes",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("free_over", sa.Integer(), server_default="0", nullable=False),
        sa.Column("same_days", sa.String(length=40), server_default=sa.text("''"), nullable=False),
        sa.Column("other_days", sa.String(length=40), server_default=sa.text("''"), nullable=False),
    )
    op.create_table(
        "courier_rates",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("courier", sa.String(length=20), server_default="steadfast", nullable=False),
        sa.Column("from_district", sa.String(length=80), nullable=False),
        sa.Column("weight_g", sa.Integer(), nullable=False),
        sa.Column("lane", sa.String(length=30), nullable=False),
        sa.Column("charge", sa.Integer(), nullable=False),
        sa.Column(
            "fetched_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.UniqueConstraint(
            "courier", "from_district", "weight_g", "lane", name="uq_courier_rates_key"
        ),
    )


def downgrade() -> None:
    op.drop_table("courier_rates")
    op.drop_table("delivery_settings")
