"""SQLAlchemy model for parameter sweep results."""

from sqlalchemy import (
    Column,
    DateTime,
    Float,
    Index,
    Integer,
    String,
    Text,
)

from ktb.models.base import Base


class ParamSweepRun(Base):
    """Stores one backtest result for a single param combo + time period."""

    __tablename__ = "param_sweep_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    sweep_id = Column(String(36), nullable=False)  # UUID grouping all runs in one sweep
    strategy = Column(String(30), nullable=False, default="grid")

    # Period
    period_start = Column(DateTime(timezone=True), nullable=False)
    period_end = Column(DateTime(timezone=True), nullable=False)
    period_label = Column(String(20), nullable=False)  # e.g. "2021-Q1"

    # Market conditions
    avg_return_pct = Column(Float, nullable=False)
    avg_volatility = Column(Float, nullable=False)  # ATR/price ratio
    avg_adx = Column(Float, nullable=False)
    market_label = Column(String(60), nullable=False)  # e.g. "bull_high_vol_trending"

    # Params — individual columns for SQL GROUP BY / WHERE
    params_json = Column(Text, nullable=False)  # Full param dict as JSON
    grid_range_pct = Column(Float, nullable=False)
    num_levels = Column(Integer, nullable=False)
    stop_loss_pct = Column(Float, nullable=False)

    # Metrics (from BacktestMetrics)
    initial_capital = Column(Float, nullable=False)
    final_equity = Column(Float, nullable=False)
    total_return_pct = Column(Float, nullable=False)
    annualized_return_pct = Column(Float, nullable=False)
    sharpe_ratio = Column(Float, nullable=False)
    sortino_ratio = Column(Float, nullable=False)
    max_drawdown_pct = Column(Float, nullable=False)
    max_drawdown_duration_bars = Column(Integer, nullable=False)
    win_rate = Column(Float, nullable=False)
    profit_factor = Column(Float, nullable=False)
    calmar_ratio = Column(Float, nullable=False)
    total_trades = Column(Integer, nullable=False)
    total_fees = Column(Float, nullable=False)

    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default="now()",
    )

    __table_args__ = (
        Index("ix_sweep_runs_sweep_id", "sweep_id"),
        Index("ix_sweep_runs_market_label", "market_label"),
        Index("ix_sweep_runs_params", "grid_range_pct", "num_levels", "stop_loss_pct"),
        Index("ix_sweep_runs_period_label", "period_label"),
    )
