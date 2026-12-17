"""Add implied_relationships and field_annotations tables

Revision ID: 009
Revises: 008
Create Date: 2026-06-19 00:00:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "009"
down_revision: Union[str, None] = "008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "implied_relationships",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("session_id", sa.String(36), nullable=False),
        sa.Column("from_table", sa.String(255), nullable=False),
        sa.Column("to_table", sa.String(255), nullable=False),
        sa.Column("join_col", sa.String(255), nullable=True),
        sa.Column("cardinality", sa.String(32), nullable=True),
        sa.Column("confidence_tier", sa.String(16), nullable=False),
        sa.Column("weighted_score", sa.Float, nullable=True),
        sa.Column("conflict", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("recommended_cardinality", sa.String(32), nullable=True),
        sa.Column("signals_json", sa.Text, nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("idx_implied_rels_session_id", "implied_relationships", ["session_id"])
    op.create_index("idx_implied_rels_session_tier", "implied_relationships", ["session_id", "confidence_tier"])

    op.create_table(
        "field_annotations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("session_id", sa.String(36), nullable=False),
        sa.Column("table_name", sa.String(255), nullable=False),
        sa.Column("field_name", sa.String(255), nullable=False),
        sa.Column("es_type", sa.String(32), nullable=False),
        sa.Column("sub_field_keyword", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("evidence_json", sa.Text, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("idx_field_annotations_session_id", "field_annotations", ["session_id"])


def downgrade() -> None:
    op.drop_index("idx_field_annotations_session_id", "field_annotations")
    op.drop_table("field_annotations")
    op.drop_index("idx_implied_rels_session_tier", "implied_relationships")
    op.drop_index("idx_implied_rels_session_id", "implied_relationships")
    op.drop_table("implied_relationships")
