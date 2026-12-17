"""Add last_pk_value and completed_at to migration_checkpoints (Epic 7 Story 7.1)

Revision ID: 005
Revises: 004
Create Date: 2026-06-11 00:00:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "005"
down_revision: Union[str, None] = "004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "migration_checkpoints", sa.Column("last_pk_value", sa.String(255), nullable=True)
    )
    op.add_column(
        "migration_checkpoints",
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("migration_checkpoints", "completed_at")
    op.drop_column("migration_checkpoints", "last_pk_value")
