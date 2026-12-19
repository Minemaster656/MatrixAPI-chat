"""Сохраняет состояние очерёдности ходов по локациям в БД.

Revision ID: c3b7e1f9a4d2
Revises: 9a4e2c7d1b55
Create Date: 2026-12-19 22:00:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c3b7e1f9a4d2"
down_revision: Union[str, Sequence[str], None] = "9a4e2c7d1b55"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "location_turns",
        sa.Column("location_slug", sa.String(length=64), nullable=False),
        sa.Column("order", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("index", sa.Integer(), nullable=True),
        sa.Column("deadline", sa.DateTime(timezone=True), nullable=True),
        sa.Column("skipped", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("generation", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.PrimaryKeyConstraint("location_slug", name="pk_location_turns"),
    )
    op.create_index(
        "ix_location_turns_deadline", "location_turns", ["deadline"]
    )


def downgrade() -> None:
    op.drop_index("ix_location_turns_deadline", table_name="location_turns")
    op.drop_table("location_turns")
