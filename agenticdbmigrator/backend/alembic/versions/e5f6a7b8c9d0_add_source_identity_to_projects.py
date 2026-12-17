"""Add source_host/source_database to projects (dedup identity)

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-08-12 15:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e5f6a7b8c9d0"
down_revision: Union[str, None] = "d4e5f6a7b8c9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Nullable: existing rows predate this column and are never matched for dedup lookups —
    # only newly-created/reused projects get a real identity going forward.
    op.add_column("projects", sa.Column("source_host", sa.String(255), nullable=True))
    op.add_column("projects", sa.Column("source_database", sa.String(255), nullable=True))


def downgrade() -> None:
    op.drop_column("projects", "source_database")
    op.drop_column("projects", "source_host")
