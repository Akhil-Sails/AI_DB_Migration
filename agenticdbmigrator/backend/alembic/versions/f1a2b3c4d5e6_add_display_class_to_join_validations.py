"""add display_class to join_validations

Story 15.3 — single-authority actionable/unverified classification, persisted so the
frontend and copilot read it rather than re-deriving the policy.

Revision ID: f1a2b3c4d5e6
Revises: 7a9b5730693a
Create Date: 2026-06-23 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "f1a2b3c4d5e6"
down_revision: Union[str, None] = "7a9b5730693a"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_ACTIONABLE = ("wrong_fk_target", "column_not_found", "type_incompatible")


def upgrade() -> None:
    op.add_column(
        "join_validations",
        sa.Column(
            "display_class",
            sa.String(length=16),
            nullable=False,
            server_default="unverified",
        ),
    )
    # Backfill existing rows from their category.
    placeholders = ", ".join(f"'{c}'" for c in _ACTIONABLE)
    op.execute(
        f"UPDATE join_validations SET display_class = 'actionable' "
        f"WHERE category IN ({placeholders})"
    )


def downgrade() -> None:
    op.drop_column("join_validations", "display_class")
