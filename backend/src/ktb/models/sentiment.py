"""SQLAlchemy model for sentiment index data (Fear & Greed, etc.)."""

from datetime import datetime

from sqlalchemy import DateTime, Float, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ktb.models.base import Base


class SentimentIndex(Base):
    """Daily sentiment index value (e.g. Crypto Fear & Greed)."""

    __tablename__ = "sentiment_index"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    source: Mapped[str] = mapped_column(String(30), nullable=False)
    date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    value: Mapped[float] = mapped_column(Float, nullable=False)
    label: Mapped[str | None] = mapped_column(String(20), nullable=True)

    __table_args__ = (
        UniqueConstraint("source", "date", name="uq_sentiment_source_date"),
        Index("ix_sentiment_source_date", "source", "date"),
    )
