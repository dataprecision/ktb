"""SQLAlchemy model for detector sweep results."""

from sqlalchemy import (
    Column,
    DateTime,
    Float,
    Index,
    Integer,
    String,
)

from ktb.models.base import Base


class DetectorSweepRun(Base):
    """Stores one result for a detector param combo over the full period."""

    __tablename__ = "detector_sweep_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    sweep_id = Column(String(36), nullable=False)

    # Detector params (individual columns for SQL filtering)
    switch_to_threshold = Column(Integer, nullable=False)
    stay_threshold = Column(Integer, nullable=False)
    confirm_candles = Column(Integer, nullable=False)
    min_hold_bars = Column(Integer, nullable=False)
    score_smooth_window = Column(Integer, nullable=False)

    # Grid params used (fixed across the sweep)
    grid_range_pct = Column(Float, nullable=False)
    num_levels = Column(Integer, nullable=False)
    stop_loss_pct = Column(Float, nullable=False)

    # Full-period metrics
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

    # Gating stats
    grid_on_pct = Column(Float, nullable=False)
    num_regime_switches = Column(Integer, nullable=False)
    total_bars = Column(Integer, nullable=False)

    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default="now()",
    )

    __table_args__ = (
        Index("ix_detector_sweep_sweep_id", "sweep_id"),
        Index(
            "ix_detector_sweep_params",
            "switch_to_threshold", "stay_threshold",
            "confirm_candles", "min_hold_bars", "score_smooth_window",
        ),
        Index("ix_detector_sweep_return", "total_return_pct"),
        Index("ix_detector_sweep_sharpe", "sharpe_ratio"),
    )
