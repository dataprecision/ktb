"""Create regime_history table.

Revision ID: 002
Revises: 001
Create Date: 2026-01-31
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "regime_history",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("symbol", sa.String(20), nullable=False),
        sa.Column("timeframe", sa.String(5), nullable=False),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("regime", sa.String(20), nullable=False),
        sa.Column("ranging_score", sa.Float(), nullable=False),
        sa.Column("trending_up_score", sa.Float(), nullable=False),
        sa.Column("trending_down_score", sa.Float(), nullable=False),
        sa.Column("high_volatility", sa.Boolean(), nullable=False, server_default="false"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_regime_symbol_tf_ts",
        "regime_history",
        ["symbol", "timeframe", "timestamp"],
    )


def downgrade() -> None:
    op.drop_index("ix_regime_symbol_tf_ts", table_name="regime_history")
    op.drop_table("regime_history")
