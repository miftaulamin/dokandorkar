"""homepage banners on merchants

Revision ID: 0012_home_banners
Revises: 0011_accounts
Create Date: 2026-12-26

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0012_home_banners"
down_revision: Union[str, None] = "0011_accounts"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "merchants",
        sa.Column(
            "banners",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.literal_column("'{\"main\":[],\"side\":null}'::jsonb"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("merchants", "banners")
