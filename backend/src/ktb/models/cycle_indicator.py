"""SQLAlchemy model for daily cycle-top indicator data.

Stores 25 indicators (8 price-derived + 17 on-chain/network) at daily resolution.
On-chain data sourced from CoinMetrics Community API and Blockchain.info.
Price-derived indicators computed from Binance daily candles.
"""

from datetime import datetime

from sqlalchemy import DateTime, Float, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ktb.models.base import Base


class CycleIndicator(Base):
    """Daily cycle-top indicator values for BTC."""

    __tablename__ = "cycle_indicators"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False)
    date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    # ── Price-derived cycle indicators ──
    # 1. Pi Cycle Top: SMA(111) / (SMA(350) × 2). Cross above 1.0 = top signal.
    pi_cycle_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    # 2. Mayer Multiple: Price / SMA(200)
    mayer_multiple: Mapped[float | None] = mapped_column(Float, nullable=True)
    # 3. 2-Year MA Multiplier: Price / SMA(730). Top when > 5.
    two_year_ma_mult: Mapped[float | None] = mapped_column(Float, nullable=True)
    # 4. 4-Year MA Multiple: Price / SMA(1460)
    four_year_ma_mult: Mapped[float | None] = mapped_column(Float, nullable=True)
    # 5. RSI 22-Day
    rsi_22: Mapped[float | None] = mapped_column(Float, nullable=True)
    # 6. Rainbow Chart band position (1=cold, 5=hot)
    rainbow_band: Mapped[float | None] = mapped_column(Float, nullable=True)
    # 7. 3-Month Annualized Ratio: (P/P_90d)^(365/90) - 1
    ann_ratio_3m: Mapped[float | None] = mapped_column(Float, nullable=True)
    # 8. Golden Ratio Multiplier: which 350d SMA × fib band (0-7)
    golden_ratio_band: Mapped[float | None] = mapped_column(Float, nullable=True)

    # ── On-chain indicators (CoinMetrics + Blockchain.info) ──
    # 9. MVRV Ratio: Market Value / Realized Value
    mvrv_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    # 10. MVRV Z-Score: rolling 1yr z-score of MVRV
    mvrv_zscore: Mapped[float | None] = mapped_column(Float, nullable=True)
    # 11. NUPL: Net Unrealized Profit/Loss = 1 - (1/MVRV)
    nupl: Mapped[float | None] = mapped_column(Float, nullable=True)
    # 12. Puell Multiple: daily miner revenue / 365d MA
    puell_multiple: Mapped[float | None] = mapped_column(Float, nullable=True)
    # 13. Stock-to-Flow Multiple: price / S2F model price
    s2f_multiple: Mapped[float | None] = mapped_column(Float, nullable=True)
    # 14. Exchange Net Flow: 30d avg (inflow - outflow) / market cap %
    exchange_netflow_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    # 15. Thermocap Multiple: market cap / cumulative miner revenue
    thermocap_multiple: Mapped[float | None] = mapped_column(Float, nullable=True)
    # 16. Exchange Supply %: BTC on exchanges / total supply × 100
    exchange_supply_pct: Mapped[float | None] = mapped_column(Float, nullable=True)

    # ── Network activity indicators (CoinMetrics) ──
    # 17. Active Address Momentum: AdrActCnt / SMA(AdrActCnt, 365). >1 = growing.
    active_addr_mom: Mapped[float | None] = mapped_column(Float, nullable=True)
    # 18. Address Balance Growth: AdrBalCnt / SMA(AdrBalCnt, 365). >1 = more holders.
    addr_bal_growth: Mapped[float | None] = mapped_column(Float, nullable=True)
    # 19. Hash Ribbon: SMA(HashRate, 30) / SMA(HashRate, 60). <1 = miner capitulation.
    hash_ribbon: Mapped[float | None] = mapped_column(Float, nullable=True)
    # 20. Fee Multiple: FeeTotNtv / SMA(FeeTotNtv, 365). High = network demand.
    fee_multiple: Mapped[float | None] = mapped_column(Float, nullable=True)
    # 21. Transfer Momentum: TxTfrCnt / SMA(TxTfrCnt, 365). Activity vs yearly avg.
    tx_momentum: Mapped[float | None] = mapped_column(Float, nullable=True)
    # 22. 1-Year ROI: direct from CoinMetrics ROI1yr.
    roi_1yr: Mapped[float | None] = mapped_column(Float, nullable=True)
    # 23. 30-Day ROI: direct from CoinMetrics ROI30d.
    roi_30d: Mapped[float | None] = mapped_column(Float, nullable=True)
    # 24. Volume Momentum: spot volume / SMA(volume, 365). Spike detection.
    vol_momentum: Mapped[float | None] = mapped_column(Float, nullable=True)
    # 25. NVM Ratio: Market Cap / AdrActCnt^1.5 / SMA of itself. Metcalfe valuation.
    nvm_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)

    __table_args__ = (
        UniqueConstraint("symbol", "date", name="uq_cycle_ind_symbol_date"),
        Index("ix_cycle_ind_symbol_date", "symbol", "date"),
    )
