"""Tests for BacktestEngine."""

from datetime import datetime, timedelta

import numpy as np
import pytest

from ktb.backtesting.engine import BacktestConfig, BacktestEngine
from ktb.data.schemas import CandleSchema, Timeframe


def make_candles(
    n: int,
    start_price: float = 50000.0,
    trend: float = 0.0,
    volatility: float = 0.02,
    symbol: str = "BTC/USDT",
    start_time: datetime | None = None,
) -> list[CandleSchema]:
    """Generate synthetic candles for testing."""
    if start_time is None:
        start_time = datetime(2025, 7, 1)

    rng = np.random.default_rng(42)
    candles = []
    price = start_price

    for i in range(n):
        ts = start_time + timedelta(hours=4 * i)
        change = price * (trend + rng.normal(0, volatility))
        open_ = price
        close = price + change
        high = max(open_, close) * (1 + abs(rng.normal(0, volatility / 2)))
        low = min(open_, close) * (1 - abs(rng.normal(0, volatility / 2)))
        volume = rng.uniform(100, 1000)

        candles.append(CandleSchema(
            symbol=symbol,
            timeframe=Timeframe.H4,
            timestamp=ts,
            open=round(open_, 2),
            high=round(high, 2),
            low=round(low, 2),
            close=round(close, 2),
            volume=round(volume, 2),
        ))
        price = close

    return candles


class TestBacktestEngine:
    def test_runs_without_error(self):
        config = BacktestConfig(initial_capital=3000.0)
        engine = BacktestEngine(config)
        candles = make_candles(300)  # ~50 days of 4h candles
        result = engine.run(candles)

        assert result.metrics.final_equity > 0
        assert len(result.equity_curve) == 300
        assert len(result.timestamps) == 300
        assert len(result.regimes) == 300

    def test_empty_candles_raises(self):
        engine = BacktestEngine()
        with pytest.raises(ValueError, match="No candle data"):
            engine.run([])

    def test_equity_curve_starts_near_initial(self):
        config = BacktestConfig(initial_capital=3000.0)
        engine = BacktestEngine(config)
        candles = make_candles(50)
        result = engine.run(candles)

        # First equity should be close to initial capital (minor fees possible)
        assert abs(result.equity_curve[0] - 3000.0) < 100

    def test_regimes_are_valid(self):
        config = BacktestConfig(initial_capital=3000.0)
        engine = BacktestEngine(config)
        candles = make_candles(300)
        result = engine.run(candles)

        valid_regimes = {"ranging", "trending_up", "trending_down", "RANGING", "TRENDING_UP", "TRENDING_DOWN"}
        for r in result.regimes:
            assert r.lower() in {"ranging", "trending_up", "trending_down"}

    def test_result_contains_config(self):
        config = BacktestConfig(initial_capital=5000.0)
        engine = BacktestEngine(config)
        candles = make_candles(50)
        result = engine.run(candles)
        assert result.config.initial_capital == 5000.0

    def test_trades_have_required_fields(self):
        config = BacktestConfig(initial_capital=3000.0)
        engine = BacktestEngine(config)
        candles = make_candles(300)
        result = engine.run(candles)

        for trade in result.trades:
            assert "timestamp" in trade
            assert "symbol" in trade
            assert "side" in trade
            assert "amount" in trade
            assert "price" in trade
            assert "fee" in trade
            assert "strategy" in trade

    def test_with_funding_rates(self):
        config = BacktestConfig(initial_capital=3000.0)
        engine = BacktestEngine(config)
        candles = make_candles(300)

        # Create funding rates every 8 hours (every 2 candles for 4h)
        funding_rates = []
        for i in range(0, 300, 2):
            ts = candles[i].timestamp
            funding_rates.append((ts, 0.0001))  # 0.01%

        result = engine.run(candles, funding_rates=funding_rates)
        assert result.metrics.final_equity > 0


class TestNoLookahead:
    """Verify the backtest doesn't peek at future data."""

    def test_split_period_produces_identical_trades(self):
        """Running backtest on [A,B] and [A,B,C] should produce
        identical trades for the [A,B] period."""
        config = BacktestConfig(initial_capital=3000.0)
        all_candles = make_candles(400)

        # Run on first 300 candles
        engine1 = BacktestEngine(config)
        result1 = engine1.run(all_candles[:300])

        # Run on all 400 candles
        engine2 = BacktestEngine(config)
        result2 = engine2.run(all_candles[:400])

        # Compare equity curve for first 300 bars
        for i in range(300):
            assert abs(result1.equity_curve[i] - result2.equity_curve[i]) < 0.01, (
                f"Equity diverged at bar {i}: {result1.equity_curve[i]} vs {result2.equity_curve[i]}"
            )

        # Compare regimes for first 300 bars
        for i in range(300):
            assert result1.regimes[i] == result2.regimes[i], (
                f"Regime diverged at bar {i}: {result1.regimes[i]} vs {result2.regimes[i]}"
            )

        # Compare trades for the overlap period
        trades_1 = result1.trades
        trades_2_subset = [
            t for t in result2.trades
            if t["timestamp"] <= result1.timestamps[-1].isoformat()
        ]
        assert len(trades_1) == len(trades_2_subset), (
            f"Trade count mismatch: {len(trades_1)} vs {len(trades_2_subset)}"
        )


class TestMetrics:
    def test_metrics_computed(self):
        config = BacktestConfig(initial_capital=3000.0)
        engine = BacktestEngine(config)
        candles = make_candles(300)
        result = engine.run(candles)

        m = result.metrics
        assert isinstance(m.total_return_pct, float)
        assert isinstance(m.sharpe_ratio, float)
        assert isinstance(m.max_drawdown_pct, float)
        assert m.max_drawdown_pct <= 0  # Drawdown is negative or zero
        assert m.total_fees >= 0
