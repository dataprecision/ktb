"""Create detector_sweep_runs table for regime detector parameter sweep.

Revision ID: 006
Revises: 005
Create Date: 2026-02-01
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
        "detector_sweep_runs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("sweep_id", sa.String(36), nullable=False),
        # Detector params
        sa.Column("switch_to_threshold", sa.Integer(), nullable=False),
        sa.Column("stay_threshold", sa.Integer(), nullable=False),
        sa.Column("confirm_candles", sa.Integer(), nullable=False),
        sa.Column("min_hold_bars", sa.Integer(), nullable=False),
        sa.Column("score_smooth_window", sa.Integer(), nullable=False),
        # Grid params
        sa.Column("grid_range_pct", sa.Float(), nullable=False),
        sa.Column("num_levels", sa.Integer(), nullable=False),
        sa.Column("stop_loss_pct", sa.Float(), nullable=False),
        # Metrics
        sa.Column("initial_capital", sa.Float(), nullable=False),
        sa.Column("final_equity", sa.Float(), nullable=False),
        sa.Column("total_return_pct", sa.Float(), nullable=False),
        sa.Column("annualized_return_pct", sa.Float(), nullable=False),
        sa.Column("sharpe_ratio", sa.Float(), nullable=False),
        sa.Column("sortino_ratio", sa.Float(), nullable=False),
        sa.Column("max_drawdown_pct", sa.Float(), nullable=False),
        sa.Column("max_drawdown_duration_bars", sa.Integer(), nullable=False),
        sa.Column("win_rate", sa.Float(), nullable=False),
        sa.Column("profit_factor", sa.Float(), nullable=False),
        sa.Column("calmar_ratio", sa.Float(), nullable=False),
        sa.Column("total_trades", sa.Integer(), nullable=False),
        sa.Column("total_fees", sa.Float(), nullable=False),
        # Gating stats
        sa.Column("grid_on_pct", sa.Float(), nullable=False),
        sa.Column("num_regime_switches", sa.Integer(), nullable=False),
        sa.Column("total_bars", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_index("ix_detector_sweep_sweep_id", "detector_sweep_runs", ["sweep_id"])
    op.create_index(
        "ix_detector_sweep_params",
        "detector_sweep_runs",
        ["switch_to_threshold", "stay_threshold", "confirm_candles",
         "min_hold_bars", "score_smooth_window"],
    )
    op.create_index("ix_detector_sweep_return", "detector_sweep_runs", ["total_return_pct"])
    op.create_index("ix_detector_sweep_sharpe", "detector_sweep_runs", ["sharpe_ratio"])


def downgrade() -> None:
    op.drop_index("ix_detector_sweep_sharpe", table_name="detector_sweep_runs")
    op.drop_index("ix_detector_sweep_return", table_name="detector_sweep_runs")
    op.drop_index("ix_detector_sweep_params", table_name="detector_sweep_runs")
    op.drop_index("ix_detector_sweep_sweep_id", table_name="detector_sweep_runs")
    op.drop_table("detector_sweep_runs")
