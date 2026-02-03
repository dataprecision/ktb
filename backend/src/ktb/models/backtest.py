"""SQLAlchemy models for backtest results and trades."""

from sqlalchemy import (
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import relationship

from ktb.models.base import Base


class BacktestRun(Base):
    """Stores results of a single backtest run."""

    __tablename__ = "backtest_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    start_date = Column(DateTime(timezone=True), nullable=False)
    end_date = Column(DateTime(timezone=True), nullable=False)
    status = Column(String(20), nullable=False, default="completed")
    version_name = Column(String(50), nullable=True)
    config_json = Column(Text, nullable=False)  # JSON: BacktestConfig + version params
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
    equity_curve_json = Column(Text, nullable=False)  # JSON array
    regime_history_json = Column(Text, nullable=False)  # JSON array
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default="now()",
    )

    trades = relationship("BacktestTrade", back_populates="run", cascade="all, delete-orphan")


class BacktestTrade(Base):
    """Individual trade within a backtest run."""

    __tablename__ = "backtest_trades"

    id = Column(Integer, primary_key=True, autoincrement=True)
    run_id = Column(Integer, ForeignKey("backtest_runs.id", ondelete="CASCADE"), nullable=False)
    timestamp = Column(DateTime(timezone=True), nullable=False)
    symbol = Column(String(20), nullable=False)
    side = Column(String(10), nullable=False)
    order_type = Column(String(20), nullable=False, default="market")
    amount = Column(Float, nullable=False)
    price = Column(Float, nullable=False)
    fee = Column(Float, nullable=False)
    pnl = Column(Float, nullable=False, default=0.0)
    strategy = Column(String(30), nullable=False)

    run = relationship("BacktestRun", back_populates="trades")
