"""Initial schema: action_items, mapping_versions, migration_checkpoints, schema_cache

Revision ID: 001
Revises:
Create Date: 2026-06-09 00:00:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "action_items",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("session_id", sa.String(36), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("role", sa.String(32), nullable=False),
        sa.Column("description", sa.Text, nullable=False),
        sa.Column("table_name", sa.String(255), nullable=True),
        sa.Column("stage", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("idx_action_items_session_id", "action_items", ["session_id"])
    op.create_index("idx_action_items_status", "action_items", ["status"])
    op.create_index("idx_action_items_role", "action_items", ["role"])

    op.create_table(
        "mapping_versions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("mapping_id", sa.String(36), nullable=False),
        sa.Column("version_number", sa.Integer, nullable=False),
        sa.Column("content", sa.JSON, nullable=False),
        sa.Column("diff_from_previous", sa.JSON, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("idx_mapping_versions_mapping_id", "mapping_versions", ["mapping_id"])

    op.create_table(
        "migration_checkpoints",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("session_id", sa.String(36), nullable=False),
        sa.Column("table_name", sa.String(255), nullable=False),
        sa.Column("batch_number", sa.Integer, nullable=False),
        sa.Column("rows_completed", sa.Integer, nullable=False, server_default="0"),
        sa.Column("fk_join_state", sa.JSON, nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "idx_migration_checkpoints_session_table",
        "migration_checkpoints",
        ["session_id", "table_name"],
    )

    op.create_table(
        "schema_cache",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("session_id", sa.String(36), nullable=False, unique=True),
        sa.Column("metadata", sa.JSON, nullable=False),
        sa.Column("cached_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("invalidated_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("schema_cache")
    op.drop_index("idx_migration_checkpoints_session_table", "migration_checkpoints")
    op.drop_table("migration_checkpoints")
    op.drop_index("idx_mapping_versions_mapping_id", "mapping_versions")
    op.drop_table("mapping_versions")
    op.drop_index("idx_action_items_role", "action_items")
    op.drop_index("idx_action_items_status", "action_items")
    op.drop_index("idx_action_items_session_id", "action_items")
    op.drop_table("action_items")
