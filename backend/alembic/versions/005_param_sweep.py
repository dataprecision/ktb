"""Create param_sweep_runs table for grid strategy parameter sweep.

Revision ID: 005
Revises: 004
Create Date: 2026-02-01
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "005"
down_revision: Union[str, None] = "004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "param_sweep_runs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("sweep_id", sa.String(36), nullable=False),
        sa.Column("strategy", sa.String(30), nullable=False, server_default="grid"),
        # Period
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("period_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("period_label", sa.String(20), nullable=False),
        # Market conditions
        sa.Column("avg_return_pct", sa.Float(), nullable=False),
        sa.Column("avg_volatility", sa.Float(), nullable=False),
        sa.Column("avg_adx", sa.Float(), nullable=False),
        sa.Column("market_label", sa.String(60), nullable=False),
        # Params
        sa.Column("params_json", sa.Text(), nullable=False),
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
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_index("ix_sweep_runs_sweep_id", "param_sweep_runs", ["sweep_id"])
    op.create_index("ix_sweep_runs_market_label", "param_sweep_runs", ["market_label"])
    op.create_index(
        "ix_sweep_runs_params",
        "param_sweep_runs",
        ["grid_range_pct", "num_levels", "stop_loss_pct"],
    )
    op.create_index("ix_sweep_runs_period_label", "param_sweep_runs", ["period_label"])


def downgrade() -> None:
    op.drop_index("ix_sweep_runs_period_label", table_name="param_sweep_runs")
    op.drop_index("ix_sweep_runs_params", table_name="param_sweep_runs")
    op.drop_index("ix_sweep_runs_market_label", table_name="param_sweep_runs")
    op.drop_index("ix_sweep_runs_sweep_id", table_name="param_sweep_runs")
    op.drop_table("param_sweep_runs")
