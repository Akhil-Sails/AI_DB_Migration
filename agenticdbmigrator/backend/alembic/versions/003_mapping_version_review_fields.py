"""Add session_id, status, feedback to mapping_versions for REVIEW/APPROVE gate

Revision ID: 003
Revises: 002
Create Date: 2026-06-11 00:00:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "003"
down_revision: Union[str, None] = "002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("mapping_versions", sa.Column("session_id", sa.String(36), nullable=True))
    op.add_column(
        "mapping_versions",
        sa.Column("status", sa.String(32), nullable=False, server_default="pending_review"),
    )
    op.add_column("mapping_versions", sa.Column("feedback", sa.Text, nullable=True))
    op.create_index("idx_mapping_versions_session_id", "mapping_versions", ["session_id"])


def downgrade() -> None:
    op.drop_index("idx_mapping_versions_session_id", "mapping_versions")
    op.drop_column("mapping_versions", "feedback")
    op.drop_column("mapping_versions", "status")
    op.drop_column("mapping_versions", "session_id")
