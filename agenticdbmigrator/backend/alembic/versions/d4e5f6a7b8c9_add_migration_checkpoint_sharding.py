"""Add shard_index/shard_lower_pk/shard_upper_pk to migration_checkpoints

Revision ID: d4e5f6a7b8c9
Revises: f1a2b3c4d5e6
Create Date: 2026-08-12 11:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d4e5f6a7b8c9"
down_revision: Union[str, None] = "f1a2b3c4d5e6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # shard_index defaults to 0 for every existing row, which preserves today's
    # one-checkpoint-per-table behaviour exactly (a table always had a single
    # implicit "shard 0"). Only tables migrated with migration_shard_count > 1
    # ever get additional shard_index values.
    op.add_column(
        "migration_checkpoints",
        sa.Column("shard_index", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "migration_checkpoints", sa.Column("shard_lower_pk", sa.String(255), nullable=True)
    )
    op.add_column(
        "migration_checkpoints", sa.Column("shard_upper_pk", sa.String(255), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("migration_checkpoints", "shard_upper_pk")
    op.drop_column("migration_checkpoints", "shard_lower_pk")
    op.drop_column("migration_checkpoints", "shard_index")
