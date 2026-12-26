"""shop settings: details, contact and website choices on merchants

Revision ID: 0008_shop_settings
Revises: 0007_stock_rebuild
Create Date: 2026-12-25

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0008_shop_settings"
down_revision: Union[str, None] = "0007_stock_rebuild"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

COLUMNS = (
    ("tagline", 160),
    ("logo", 500),
    ("phone", 20),
    ("whatsapp", 20),
    ("email", 200),
    ("address", 500),
    ("hours", 160),
    ("icon", 500),
    ("business_type", 40),
)
SWITCHES = (("show_sold", "false"), ("ask_email", "false"), ("promo_box", "true"), ("policy_tick", "false"))


def upgrade() -> None:
    for name, length in COLUMNS:
        op.add_column(
            "merchants",
            sa.Column(name, sa.String(length=length), server_default=sa.text("''"), nullable=False),
        )
    op.add_column(
        "merchants",
        sa.Column("language", sa.String(length=2), server_default=sa.text("'bn'"), nullable=False),
    )
    for name, default in SWITCHES:
        op.add_column(
            "merchants",
            sa.Column(name, sa.Boolean(), server_default=sa.text(default), nullable=False),
        )


def downgrade() -> None:
    for name, _ in reversed(SWITCHES):
        op.drop_column("merchants", name)
    op.drop_column("merchants", "language")
    for name, _ in reversed(COLUMNS):
        op.drop_column("merchants", name)
