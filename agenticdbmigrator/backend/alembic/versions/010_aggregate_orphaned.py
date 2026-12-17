"""Add orphaned and isolation_reason columns to aggregate_definitions

Revision ID: 010
Revises: 009
Create Date: 2026-06-19 00:00:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "010"
down_revision: Union[str, None] = "009"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("aggregate_definitions") as batch_op:
        batch_op.add_column(
            sa.Column("orphaned", sa.Boolean, nullable=False, server_default=sa.false())
        )
        batch_op.add_column(
            sa.Column("isolation_reason", sa.String(64), nullable=True)
        )


def downgrade() -> None:
    with op.batch_alter_table("aggregate_definitions") as batch_op:
        batch_op.drop_column("isolation_reason")
        batch_op.drop_column("orphaned")
