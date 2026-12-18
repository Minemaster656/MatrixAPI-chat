"""Добавляет kind='comment' для нон-РП комментариев (//...).

Revision ID: 3f9c1a6d2b70
Revises: c8f7d68fb4c2
Create Date: 2026-12-19 18:00:00.000000
"""

from typing import Sequence, Union

from alembic import op

revision: str = "3f9c1a6d2b70"
down_revision: Union[str, Sequence[str], None] = "c8f7d68fb4c2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("messages", schema=None) as batch_op:
        batch_op.drop_constraint("ck_messages_kind", type_="check")
        batch_op.create_check_constraint(
            "ck_messages_kind", "kind IN ('say', 'emote', 'system', 'comment')"
        )


def downgrade() -> None:
    with op.batch_alter_table("messages", schema=None) as batch_op:
        batch_op.drop_constraint("ck_messages_kind", type_="check")
        batch_op.create_check_constraint(
            "ck_messages_kind", "kind IN ('say', 'emote', 'system')"
        )
