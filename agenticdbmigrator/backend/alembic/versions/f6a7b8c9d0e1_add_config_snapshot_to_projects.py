"""Add config_snapshot to projects (the settings a migration was confirmed with)

Revision ID: f6a7b8c9d0e1
Revises: e5f6a7b8c9d0
Create Date: 2026-12-19 22:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f6a7b8c9d0e1"
down_revision: Union[str, None] = "e5f6a7b8c9d0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Nullable: projects created before this column have no snapshot to show.
    op.add_column("projects", sa.Column("config_snapshot", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("projects", "config_snapshot")
