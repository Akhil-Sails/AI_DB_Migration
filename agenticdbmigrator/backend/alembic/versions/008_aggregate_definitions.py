"""Add aggregate_definitions table for Aggregate Discovery stage

Revision ID: 008
Revises: 007
Create Date: 2026-06-18 00:00:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "008"
down_revision: Union[str, None] = "007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "aggregate_definitions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("session_id", sa.String(36), nullable=False),
        sa.Column("cluster_id", sa.String(64), nullable=False),
        sa.Column("aggregate_root", sa.String(255), nullable=False),
        sa.Column("owned_tables", sa.JSON, nullable=False, server_default="[]"),
        sa.Column("index_name", sa.String(128), nullable=False),
        sa.Column("reasoning", sa.Text, nullable=True),
        sa.Column("skip", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("status", sa.String(32), nullable=False, server_default="proposed"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("idx_aggregate_definitions_session_id", "aggregate_definitions", ["session_id"])
    op.create_index("idx_aggregate_definitions_status", "aggregate_definitions", ["status"])


def downgrade() -> None:
    op.drop_index("idx_aggregate_definitions_status", "aggregate_definitions")
    op.drop_index("idx_aggregate_definitions_session_id", "aggregate_definitions")
    op.drop_table("aggregate_definitions")
