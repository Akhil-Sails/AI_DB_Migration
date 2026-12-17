"""add fingerprint to scan_telemetry

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-06-21 12:00:00.000000

"""
import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "c3d4e5f6a7b8"
down_revision = "b2c3d4e5f6a7"
branch_labels = None
depends_on = None

def upgrade() -> None:
    # We use batch_alter_table for SQLite compatibility
    with op.batch_alter_table("scan_telemetry") as batch_op:
        batch_op.add_column(sa.Column("fingerprint", sa.JSON(), nullable=True))

def downgrade() -> None:
    with op.batch_alter_table("scan_telemetry") as batch_op:
        batch_op.drop_column("fingerprint")
