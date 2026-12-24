"""categories table, filled from the names already used on products

Revision ID: 0006_categories
Revises: 0005_stock_movements
Create Date: 2026-12-24

"""
import re
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0006_categories"
down_revision: Union[str, None] = "0005_stock_movements"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    categories = op.create_table(
        "categories",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "merchant_id",
            sa.Integer(),
            sa.ForeignKey("merchants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("bn", sa.String(length=80), server_default=sa.text("''"), nullable=False),
        sa.Column("slug", sa.String(length=100), nullable=False),
        sa.Column("img", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column("position", sa.Integer(), server_default="0", nullable=False),
        sa.Column("visible", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("merchant_id", "slug", name="uq_categories_merchant_slug"),
    )
    op.create_index(
        "uq_categories_merchant_name", "categories", ["merchant_id", sa.text("lower(name)")], unique=True
    )

    conn = op.get_bind()
    # Tidy spacing, then merge spellings that differ only by case ("face" / "Face").
    conn.execute(
        sa.text(
            r"UPDATE products SET category = btrim(regexp_replace(category, '\s+', ' ', 'g')) "
            r"WHERE category <> btrim(regexp_replace(category, '\s+', ' ', 'g'))"
        )
    )
    conn.execute(
        sa.text(
            "UPDATE products p SET category = c.name FROM ("
            "  SELECT DISTINCT ON (merchant_id, lower(category)) merchant_id, category AS name"
            "  FROM products WHERE category <> '' GROUP BY merchant_id, category"
            "  ORDER BY merchant_id, lower(category), count(*) DESC, category"
            ") c WHERE p.merchant_id = c.merchant_id AND lower(p.category) = lower(c.name)"
            " AND p.category <> c.name"
        )
    )
    rows, used, position = [], set(), {}
    for merchant_id, name in conn.execute(
        sa.text(
            "SELECT merchant_id, category FROM products WHERE category <> '' "
            "GROUP BY merchant_id, category ORDER BY merchant_id, category"
        )
    ):
        base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "category"
        slug, n = base, 2
        while (merchant_id, slug) in used:
            slug, n = f"{base}-{n}", n + 1
        used.add((merchant_id, slug))
        pos = position.get(merchant_id, 0)
        position[merchant_id] = pos + 1
        rows.append({"merchant_id": merchant_id, "name": name, "slug": slug, "position": pos})
    if rows:
        op.bulk_insert(categories, rows)


def downgrade() -> None:
    op.drop_index("uq_categories_merchant_name", table_name="categories")
    op.drop_table("categories")
