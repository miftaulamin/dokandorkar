"""stock rebuild: low_stock_at, deducted_qty, movement reason and order link

Revision ID: 0007_stock_rebuild
Revises: 0006_categories
Create Date: 2026-12-24

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0007_stock_rebuild"
down_revision: Union[str, None] = "0006_categories"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "products",
        sa.Column("low_stock_at", sa.Integer(), server_default="3", nullable=False),
    )
    op.create_check_constraint(
        "ck_products_low_stock_at_nonnegative", "products", "low_stock_at >= 0"
    )

    op.add_column(
        "order_items",
        sa.Column("deducted_qty", sa.Integer(), server_default="0", nullable=False),
    )
    op.create_check_constraint(
        "ck_order_items_deducted_nonnegative", "order_items", "deducted_qty >= 0"
    )
    op.create_index("ix_order_items_product_id", "order_items", ["product_id"])

    op.add_column(
        "stock_movements",
        sa.Column("reason", sa.String(length=20), server_default="correction", nullable=False),
    )
    op.add_column("stock_movements", sa.Column("order_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_stock_movements_order_id_orders",
        "stock_movements",
        "orders",
        ["order_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_stock_movements_order_id", "stock_movements", ["order_id"])

    op.execute(
        "UPDATE order_items oi SET deducted_qty = oi.qty FROM orders o "
        "WHERE oi.order_id = o.id AND o.status IN ('shipped','delivered') "
        "AND oi.product_id IS NOT NULL"
    )


def downgrade() -> None:
    op.drop_index("ix_stock_movements_order_id", table_name="stock_movements")
    op.drop_constraint("fk_stock_movements_order_id_orders", "stock_movements", type_="foreignkey")
    op.drop_column("stock_movements", "order_id")
    op.drop_column("stock_movements", "reason")

    op.drop_index("ix_order_items_product_id", table_name="order_items")
    op.drop_constraint("ck_order_items_deducted_nonnegative", "order_items", type_="check")
    op.drop_column("order_items", "deducted_qty")

    op.drop_constraint("ck_products_low_stock_at_nonnegative", "products", type_="check")
    op.drop_column("products", "low_stock_at")
