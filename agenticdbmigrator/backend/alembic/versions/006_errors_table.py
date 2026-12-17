"""Add errors table for Epic 9 Story 9.1 (Errors Panel + Error Taxonomy)

Revision ID: 006
Revises: 005
Create Date: 2026-06-12 00:00:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "006"
down_revision: Union[str, None] = "005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "errors",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("session_id", sa.String(36), nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("message", sa.Text, nullable=False),
        sa.Column("table_name", sa.String(255), nullable=True),
        sa.Column("stage", sa.String(32), nullable=False),
        sa.Column("actionable_for", sa.String(32), nullable=False),
        sa.Column("retryable", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("blocking", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("technical_details", sa.Text, nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("idx_errors_session_id", "errors", ["session_id"])
    op.create_index("idx_errors_status", "errors", ["status"])


def downgrade() -> None:
    op.drop_index("idx_errors_status", "errors")
    op.drop_index("idx_errors_session_id", "errors")
    op.drop_table("errors")
