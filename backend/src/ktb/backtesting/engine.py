"""Backtest engine — event-driven per-candle simulation.

Event loop per candle:
1. Process candle through simulated exchange (fills pending orders)
2. Notify strategies of fills
3. Get indicators at index i (no lookahead)
4. Run regime detector
5. Handle regime transitions
6. Run active strategy on_candle()
7. Run always-on strategies (funding arb)
8. Apply funding payments if 8h mark
9. Record equity, regime, trades
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

import numpy as np

from ktb.backtesting.metrics import BacktestMetrics, compute_metrics
from ktb.backtesting.simulated_exchange import SimulatedExchange
from ktb.config.versions import StrategyVersion
from ktb.data.schemas import CandleSchema, Timeframe
from ktb.indicators.engine import IndicatorEngine, IndicatorResult
from ktb.regime.detector import RegimeDetector
from ktb.regime.types import MarketRegime, RegimeState
from ktb.risk.manager import RiskManager
from ktb.strategies.base import BaseStrategy
from ktb.strategies.funding_arb import FundingArbStrategy
from ktb.strategies.grid import GridStrategy
from ktb.strategies.momentum import MomentumStrategy


@dataclass
class BacktestConfig:
    """Configuration for a backtest run."""

    initial_capital: float = 3000.0
    grid_capital: float = 1200.0
    momentum_capital: float = 1200.0
    arb_capital: float = 300.0
    start_date: datetime | None = None
    end_date: datetime | None = None
    version: StrategyVersion | None = None


@dataclass
class BacktestResult:
    """Full results from a backtest run."""

    config: BacktestConfig
    metrics: BacktestMetrics
    equity_curve: list[float] = field(default_factory=list)
    timestamps: list[datetime] = field(default_factory=list)
    regimes: list[str] = field(default_factory=list)
    trades: list[dict] = field(default_factory=list)


class BacktestEngine:
    """Event-driven backtesting engine."""

    def __init__(self, config: BacktestConfig | None = None):
        self.config = config or BacktestConfig()

    def run(
        self,
        candles: list[CandleSchema],
        funding_rates: list[tuple[datetime, float]] | None = None,
    ) -> BacktestResult:
        """Run backtest on candle data.

        Args:
            candles: OHLCV candles sorted by timestamp
            funding_rates: Optional list of (timestamp, rate) for funding arb

        Returns:
            BacktestResult with metrics, equity curve, regime history, trades
        """
        if not candles:
            raise ValueError("No candle data provided")

        # Initialize components
        exchange = SimulatedExchange(self.config.initial_capital)
        indicator_engine = IndicatorEngine()
        v = self.config.version

        if v:
            regime_detector = RegimeDetector(
                switch_to_threshold=v.regime.switch_to_threshold,
                stay_threshold=v.regime.stay_threshold,
                confirm_candles=v.regime.confirm_candles,
                min_hold_bars=v.regime.min_hold_bars,
                score_smooth_window=v.regime.score_smooth_window,
            )
        else:
            regime_detector = RegimeDetector()

        risk_manager = RiskManager()
        regime_state = RegimeState(current=MarketRegime.RANGING)

        # Initialize strategies
        symbol = candles[0].symbol
        if v:
            grid = GridStrategy(
                symbol=symbol,
                capital=self.config.grid_capital,
                grid_range_pct=v.grid.grid_range_pct,
                num_levels=v.grid.num_levels,
                recalibrate_hours=v.grid.recalibrate_hours,
                recalibrate_shift_pct=v.grid.recalibrate_shift_pct,
                stop_loss_pct=v.grid.stop_loss_pct,
                min_range_pct=v.grid.min_range_pct,
                max_range_pct=v.grid.max_range_pct,
                atr_range_mult=v.grid.atr_range_mult,
            )
            momentum = MomentumStrategy(
                symbol=symbol,
                capital=self.config.momentum_capital,
                max_leverage=v.momentum.max_leverage,
                risk_per_trade_pct=v.momentum.risk_per_trade_pct,
                stop_atr_mult=v.momentum.stop_atr_mult,
                trail_atr_mult=v.momentum.trail_atr_mult,
                trail_activate_atr=v.momentum.trail_activate_atr,
                rsi_lower=v.momentum.rsi_lower,
                rsi_upper=v.momentum.rsi_upper,
                volume_mult=v.momentum.volume_mult,
                continuation_adx=v.momentum.continuation_adx,
                continuation_ema_sep=v.momentum.continuation_ema_sep,
            )
            funding_arb = FundingArbStrategy(
                symbol=symbol,
                capital=self.config.arb_capital,
                entry_rate_threshold=v.funding_arb.entry_rate_threshold,
                exit_rate_threshold=v.funding_arb.exit_rate_threshold,
                exit_consecutive_periods=v.funding_arb.exit_consecutive_periods,
            )
        else:
            grid = GridStrategy(symbol=symbol, capital=self.config.grid_capital)
            momentum = MomentumStrategy(symbol=symbol, capital=self.config.momentum_capital)
            funding_arb = FundingArbStrategy(symbol=symbol, capital=self.config.arb_capital)

        # Start with grid active (default RANGING regime)
        grid.activate()

        # Prepare arrays for indicators
        opens = np.array([c.open for c in candles], dtype=np.float64)
        highs = np.array([c.high for c in candles], dtype=np.float64)
        lows = np.array([c.low for c in candles], dtype=np.float64)
        closes = np.array([c.close for c in candles], dtype=np.float64)
        volumes = np.array([c.volume for c in candles], dtype=np.float64)

        # Compute all indicators at once (O(n), safe because causal)
        indicators = indicator_engine.compute_full(opens, highs, lows, closes, volumes)

        # Build funding rate lookup
        fr_lookup: dict[str, float] = {}
        if funding_rates:
            for ts, rate in funding_rates:
                key = ts.strftime("%Y-%m-%d-%H")
                fr_lookup[key] = rate

        # Result tracking
        equity_curve: list[float] = []
        timestamps: list[datetime] = []
        regimes: list[str] = []
        trade_pnls: list[float] = []
        all_trades: list[dict] = []

        # Main event loop
        for i, candle in enumerate(candles):
            ts = candle.timestamp

            # 1. Process candle through exchange (fills pending orders)
            fills = exchange.process_candle(
                candle.symbol, ts, candle.open, candle.high, candle.low, candle.close
            )

            # 2. Notify strategies of fills and process reactive orders
            for fill in fills:
                fill_orders = grid.on_fill(fill)
                fill_orders.extend(momentum.on_fill(fill))
                for order in fill_orders:
                    exchange.place_order(order)
                if fill.pnl != 0:
                    trade_pnls.append(fill.pnl)
                all_trades.append({
                    "timestamp": ts.isoformat(),
                    "symbol": fill.symbol,
                    "side": fill.side.value,
                    "amount": fill.amount,
                    "price": fill.price,
                    "fee": fill.fee,
                    "pnl": fill.pnl,
                    "strategy": fill.strategy,
                })

            # 3-4. Run regime detector
            regime_state = regime_detector.update(regime_state, indicators, i)

            # 5. Handle regime transitions
            self._handle_regime_transition(regime_state.current, grid, momentum)

            # 6. Run active strategies
            risk_manager.update_equity(
                exchange.get_equity({candle.symbol: candle.close})
            )
            risk_manager.check_circuit_breakers()

            for strategy in [grid, momentum]:
                orders = strategy.on_candle(
                    i, ts, candle.open, candle.high, candle.low,
                    candle.close, candle.volume, indicators,
                )
                # Cancel existing orders on recalibration (grid places many)
                if orders and strategy.name == "grid":
                    exchange.cancel_strategy_orders("grid")
                approved = risk_manager.validate_orders(orders)
                for order in approved:
                    exchange.place_order(order)

            # 7. Funding arb (always on)
            fr_key = ts.strftime("%Y-%m-%d-%H")
            if fr_key in fr_lookup:
                fr_orders = funding_arb.check_funding_rate(
                    fr_lookup[fr_key], candle.close, ts
                )
                for order in fr_orders:
                    exchange.place_order(order)

                # Apply funding payment to open positions
                if funding_arb.in_position:
                    exchange.apply_funding_payment(candle.symbol, fr_lookup[fr_key])

            # 9. Record equity and regime
            equity = exchange.get_equity({candle.symbol: candle.close})
            equity_curve.append(equity)
            timestamps.append(ts)
            regimes.append(regime_state.current.value)

        # Compute metrics
        metrics = compute_metrics(
            equity_curve,
            trade_pnls,
            exchange.total_fees,
        )

        return BacktestResult(
            config=self.config,
            metrics=metrics,
            equity_curve=equity_curve,
            timestamps=timestamps,
            regimes=regimes,
            trades=all_trades,
        )

    def _handle_regime_transition(
        self,
        regime: MarketRegime,
        grid: GridStrategy,
        momentum: MomentumStrategy,
    ) -> None:
        """Activate/deactivate strategies based on regime."""
        if regime == MarketRegime.RANGING:
            if not grid.active:
                grid.activate()
            if momentum.active:
                momentum.deactivate()
        elif regime in (MarketRegime.TRENDING_UP, MarketRegime.TRENDING_DOWN):
            if grid.active:
                grid.deactivate()
            if not momentum.active:
                momentum.activate()
