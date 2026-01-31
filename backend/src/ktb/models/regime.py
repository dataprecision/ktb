"""SQLAlchemy model for regime history."""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from ktb.models.base import Base


class RegimeHistory(Base):
    """Historical regime detection record."""

    __tablename__ = "regime_history"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(5), nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    regime: Mapped[str] = mapped_column(String(20), nullable=False)
    ranging_score: Mapped[float] = mapped_column(Float, nullable=False)
    trending_up_score: Mapped[float] = mapped_column(Float, nullable=False)
    trending_down_score: Mapped[float] = mapped_column(Float, nullable=False)
    high_volatility: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    __table_args__ = (
        Index("ix_regime_symbol_tf_ts", "symbol", "timeframe", "timestamp"),
    )
