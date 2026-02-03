"""Create cycle_indicators table for daily cycle-top indicator data.

Stores 16 indicators (8 price-derived + 8 on-chain) per symbol per day.

Revision ID: 008
Revises: 007
Create Date: 2026-02-02
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "008"
down_revision: Union[str, None] = "007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "cycle_indicators",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("symbol", sa.String(20), nullable=False),
        sa.Column("date", sa.DateTime(timezone=True), nullable=False),
        # Price-derived (8)
        sa.Column("pi_cycle_ratio", sa.Float(), nullable=True),
        sa.Column("mayer_multiple", sa.Float(), nullable=True),
        sa.Column("two_year_ma_mult", sa.Float(), nullable=True),
        sa.Column("four_year_ma_mult", sa.Float(), nullable=True),
        sa.Column("rsi_22", sa.Float(), nullable=True),
        sa.Column("rainbow_band", sa.Float(), nullable=True),
        sa.Column("ann_ratio_3m", sa.Float(), nullable=True),
        sa.Column("golden_ratio_band", sa.Float(), nullable=True),
        # On-chain (8)
        sa.Column("mvrv_ratio", sa.Float(), nullable=True),
        sa.Column("mvrv_zscore", sa.Float(), nullable=True),
        sa.Column("nupl", sa.Float(), nullable=True),
        sa.Column("puell_multiple", sa.Float(), nullable=True),
        sa.Column("s2f_multiple", sa.Float(), nullable=True),
        sa.Column("exchange_netflow_pct", sa.Float(), nullable=True),
        sa.Column("thermocap_multiple", sa.Float(), nullable=True),
        sa.Column("exchange_supply_pct", sa.Float(), nullable=True),
        # Constraints
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("symbol", "date", name="uq_cycle_ind_symbol_date"),
    )
    op.create_index("ix_cycle_ind_symbol_date", "cycle_indicators", ["symbol", "date"])


def downgrade() -> None:
    op.drop_index("ix_cycle_ind_symbol_date", table_name="cycle_indicators")
    op.drop_table("cycle_indicators")
