"""Add review_tokens table for Tech Lead shareable review links

Revision ID: 004
Revises: 003
Create Date: 2026-06-11 00:00:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "004"
down_revision: Union[str, None] = "003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "review_tokens",
        sa.Column("token", sa.String(36), primary_key=True),
        sa.Column("session_id", sa.String(36), nullable=False),
        sa.Column("role", sa.String(32), nullable=False, server_default="tech_lead"),
        sa.Column("active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("idx_review_tokens_session_id", "review_tokens", ["session_id"])


def downgrade() -> None:
    op.drop_index("idx_review_tokens_session_id", "review_tokens")
    op.drop_table("review_tokens")
