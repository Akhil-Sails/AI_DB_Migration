"""add_migration_runs and stage_artifacts

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2026-06-20 17:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b2c3d4e5f6a7'
down_revision: Union[str, None] = 'a1b2c3d4e5f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'migration_runs',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('source', sa.String(length=16), nullable=False),
        sa.Column('status', sa.String(length=32), nullable=False),
        sa.Column('current_stage', sa.String(length=32), nullable=True),
        sa.Column('session_id', sa.String(length=36), nullable=True),
        sa.Column('scan_id', sa.String(length=36), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('idx_migration_runs_session', 'migration_runs', ['session_id'], unique=False)
    op.create_index('idx_migration_runs_scan', 'migration_runs', ['scan_id'], unique=False)

    op.create_table(
        'stage_artifacts',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('run_id', sa.String(length=36), nullable=False),
        sa.Column('stage', sa.String(length=32), nullable=False),
        sa.Column('schema_version', sa.Integer(), nullable=False),
        sa.Column('status', sa.String(length=32), nullable=False),
        sa.Column('payload', sa.JSON(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('run_id', 'stage', name='uq_stage_artifacts_run_stage'),
    )
    op.create_index('idx_stage_artifacts_run', 'stage_artifacts', ['run_id'], unique=False)


def downgrade() -> None:
    op.drop_index('idx_stage_artifacts_run', table_name='stage_artifacts')
    op.drop_table('stage_artifacts')
    op.drop_index('idx_migration_runs_scan', table_name='migration_runs')
    op.drop_index('idx_migration_runs_session', table_name='migration_runs')
    op.drop_table('migration_runs')
