"""Add version_name column to backtest_runs.

Revision ID: 004
Revises: 003
Create Date: 2026-01-31
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "004"
down_revision: Union[str, None] = "003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "backtest_runs",
        sa.Column("version_name", sa.String(50), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("backtest_runs", "version_name")
