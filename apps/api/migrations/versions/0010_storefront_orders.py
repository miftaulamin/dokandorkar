"""storefront orders: customer email and request key

Revision ID: 0010_storefront_orders
Revises: 0009_delivery
Create Date: 2026-12-26

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0010_storefront_orders"
down_revision: Union[str, None] = "0009_delivery"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "orders",
        sa.Column("customer_email", sa.String(length=200), server_default=sa.text("''"), nullable=False),
    )
    op.add_column("orders", sa.Column("request_key", sa.String(length=36), nullable=True))
    op.create_unique_constraint(
        "uq_orders_merchant_request_key", "orders", ["merchant_id", "request_key"]
    )


def downgrade() -> None:
    op.drop_constraint("uq_orders_merchant_request_key", "orders", type_="unique")
    op.drop_column("orders", "request_key")
    op.drop_column("orders", "customer_email")
