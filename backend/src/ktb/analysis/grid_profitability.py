"""Analysis 2: Grid profitability signals — inflection points and threshold classifier.

Runs a full grid backtest with the best params, tracks cumulative equity,
computes rolling PnL, finds zero-crossing inflection points, and analyzes
what indicator values look like at those transitions.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

import numpy as np

from ktb.backtesting.simulated_exchange import SimulatedExchange
from ktb.indicators.engine import IndicatorResult
from ktb.strategies.grid import GridStrategy
from ktb.sweep.grid_backtest import GridSweepParams


@dataclass
class InflectionPoint:
    """Point where rolling grid PnL crosses zero."""

    idx: int
    timestamp: datetime
    direction: str  # "profitable" = crossed above zero, "unprofitable" = crossed below
    rolling_pnl_before: float
    rolling_pnl_after: float


@dataclass
class IndicatorSnapshot:
    """Indicator values at an inflection point."""

    adx: float
    rsi: float
    bb_width: float
    bb_width_sma_ratio: float  # bb_width / SMA(bb_width, 20)
    atr: float
    atr_sma_ratio: float  # atr / SMA(atr, 20)
    ema_9: float
    ema_21: float
    ema_200: float
    ema_alignment: str  # "bullish" (9>21>200), "bearish" (9<21<200), "mixed"
    volume_sma_ratio: float  # recent volume vs SMA(volume, 20)
    plus_di: float
    minus_di: float


@dataclass
class IndicatorProfile:
    """Statistics of indicator values at inflection points."""

    # Mean indicator values at grid-ON transitions (becoming profitable)
    grid_on_means: dict[str, float] = field(default_factory=dict)
    # Mean indicator values at grid-OFF transitions (becoming unprofitable)
    grid_off_means: dict[str, float] = field(default_factory=dict)
    # Per-inflection snapshots for detailed analysis
    on_snapshots: list[IndicatorSnapshot] = field(default_factory=list)
    off_snapshots: list[IndicatorSnapshot] = field(default_factory=list)


@dataclass
class ThresholdRule:
    """A simple indicator threshold rule for grid on/off decisions."""

    indicator: str
    operator: str  # "<" or ">"
    threshold: float
    accuracy: float  # How well this single rule separates on/off


@dataclass
class ThresholdClassifier:
    """Collection of threshold rules for grid gating."""

    rules: list[ThresholdRule] = field(default_factory=list)
    combined_accuracy: float = 0.0  # Accuracy when all rules applied together


class GridProfitabilityAnalyzer:
    """Run grid backtest with rolling window to find profitability inflection points."""

    def __init__(
        self,
        timestamps: np.ndarray,
        opens: np.ndarray,
        highs: np.ndarray,
        lows: np.ndarray,
        closes: np.ndarray,
        volumes: np.ndarray,
        indicators: IndicatorResult,
        grid_params: GridSweepParams,
        capital: float = 1200.0,
    ):
        self.timestamps = timestamps
        self.opens = opens
        self.highs = highs
        self.lows = lows
        self.closes = closes
        self.volumes = volumes
        self.indicators = indicators
        self.grid_params = grid_params
        self.capital = capital
        self.n_bars = len(timestamps)

    def run_full_backtest(self) -> list[float]:
        """Run a single full grid backtest and return equity curve.

        Returns:
            List of equity values, one per bar.
        """
        symbol = "BTC/USDT"
        exchange = SimulatedExchange(self.capital)
        grid = GridStrategy(
            symbol=symbol,
            capital=self.capital,
            grid_range_pct=self.grid_params.grid_range_pct,
            num_levels=self.grid_params.num_levels,
            recalibrate_hours=self.grid_params.recalibrate_hours,
            recalibrate_shift_pct=self.grid_params.recalibrate_shift_pct,
            stop_loss_pct=self.grid_params.stop_loss_pct,
            min_range_pct=self.grid_params.min_range_pct,
            max_range_pct=self.grid_params.max_range_pct,
            atr_range_mult=self.grid_params.atr_range_mult,
        )
        grid.activate()

        equity_curve: list[float] = []

        for i in range(self.n_bars):
            ts = self.timestamps[i]
            if isinstance(ts, np.datetime64):
                ts = ts.astype("datetime64[ms]").astype(datetime)
            o, h, l, c, v = (
                self.opens[i], self.highs[i], self.lows[i],
                self.closes[i], self.volumes[i],
            )

            # Process candle
            fills = exchange.process_candle(symbol, ts, o, h, l, c)
            for fill in fills:
                reactive_orders = grid.on_fill(fill)
                for order in reactive_orders:
                    exchange.place_order(order)

            # Grid on_candle
            orders = grid.on_candle(i, ts, o, h, l, c, v, self.indicators)
            if orders:
                exchange.cancel_strategy_orders("grid")
                for order in orders:
                    exchange.place_order(order)

            equity = exchange.get_equity({symbol: c})
            equity_curve.append(equity)

        return equity_curve

    def compute_rolling_pnl(self, equity_curve: list[float], window_bars: int = 2016) -> np.ndarray:
        """Compute rolling grid PnL over a sliding window.

        For 5m candles: 2016 bars = 7 days rolling window.
        For 4h candles: 42 bars ~ 7 days.

        Args:
            equity_curve: Full equity curve from run_full_backtest()
            window_bars: Rolling window size in bars

        Returns:
            Array of rolling PnL values (equity[i] - equity[i-window]).
            First `window_bars` entries are NaN.
        """
        eq = np.array(equity_curve, dtype=np.float64)
        n = len(eq)
        rolling_pnl = np.full(n, np.nan)

        for i in range(window_bars, n):
            rolling_pnl[i] = eq[i] - eq[i - window_bars]

        return rolling_pnl

    def find_inflection_points(self, rolling_pnl: np.ndarray) -> list[InflectionPoint]:
        """Find points where rolling PnL crosses zero (profitable <-> unprofitable).

        Args:
            rolling_pnl: Output from compute_rolling_pnl()

        Returns:
            List of InflectionPoint sorted by index.
        """
        inflections: list[InflectionPoint] = []
        valid_mask = ~np.isnan(rolling_pnl)
        valid_indices = np.where(valid_mask)[0]

        if len(valid_indices) < 2:
            return inflections

        for j in range(1, len(valid_indices)):
            prev_idx = valid_indices[j - 1]
            curr_idx = valid_indices[j]
            prev_val = rolling_pnl[prev_idx]
            curr_val = rolling_pnl[curr_idx]

            # Zero crossing
            if (prev_val <= 0 and curr_val > 0) or (prev_val >= 0 and curr_val < 0):
                ts = self.timestamps[curr_idx]
                if isinstance(ts, np.datetime64):
                    ts = ts.astype("datetime64[ms]").astype(datetime)

                direction = "profitable" if curr_val > 0 else "unprofitable"
                inflections.append(InflectionPoint(
                    idx=curr_idx,
                    timestamp=ts,
                    direction=direction,
                    rolling_pnl_before=float(prev_val),
                    rolling_pnl_after=float(curr_val),
                ))

        return inflections

    def analyze_indicators_at_inflections(
        self, inflection_points: list[InflectionPoint],
    ) -> IndicatorProfile:
        """For each inflection point, snapshot all indicator values.

        Returns statistics about indicator values at grid-on vs grid-off transitions.
        """
        profile = IndicatorProfile()

        for ip in inflection_points:
            snap = self._snapshot_indicators(ip.idx)
            if snap is None:
                continue

            if ip.direction == "profitable":
                profile.on_snapshots.append(snap)
            else:
                profile.off_snapshots.append(snap)

        # Compute means
        profile.grid_on_means = self._compute_snapshot_means(profile.on_snapshots)
        profile.grid_off_means = self._compute_snapshot_means(profile.off_snapshots)

        return profile

    def build_threshold_classifier(
        self,
        indicator_profile: IndicatorProfile,
    ) -> ThresholdClassifier:
        """Derive simple indicator thresholds for grid on/off decisions.

        Not ML -- just find the threshold values that best separate
        profitable from unprofitable periods based on indicator snapshots.
        """
        classifier = ThresholdClassifier()

        all_on = indicator_profile.on_snapshots
        all_off = indicator_profile.off_snapshots

        if not all_on or not all_off:
            return classifier

        # Test each indicator as a single-rule classifier
        indicator_fields = [
            ("adx", "<"),       # Lower ADX → more ranging → grid ON
            ("bb_width", "<"),  # Tighter bands → grid ON
            ("atr_sma_ratio", "<"),  # Lower relative volatility → grid ON
            ("rsi", None),      # RSI near 50 → ranging
            ("volume_sma_ratio", "<"),  # Lower volume → ranging → grid ON
            ("bb_width_sma_ratio", "<"),  # Below-avg band width → grid ON
        ]

        for ind_name, preferred_op in indicator_fields:
            on_vals = [getattr(s, ind_name) for s in all_on if not np.isnan(getattr(s, ind_name))]
            off_vals = [getattr(s, ind_name) for s in all_off if not np.isnan(getattr(s, ind_name))]

            if not on_vals or not off_vals:
                continue

            on_mean = float(np.mean(on_vals))
            off_mean = float(np.mean(off_vals))

            # Determine best operator and threshold
            if preferred_op == "<":
                # grid ON when indicator < threshold
                threshold = (on_mean + off_mean) / 2
                op = "<"
                correct = sum(1 for v in on_vals if v < threshold) + \
                    sum(1 for v in off_vals if v >= threshold)
            elif preferred_op == ">":
                threshold = (on_mean + off_mean) / 2
                op = ">"
                correct = sum(1 for v in on_vals if v > threshold) + \
                    sum(1 for v in off_vals if v <= threshold)
            else:
                # RSI: grid ON when near 50 → use distance from 50
                on_dist = [abs(v - 50) for v in on_vals]
                off_dist = [abs(v - 50) for v in off_vals]
                threshold = (float(np.mean(on_dist)) + float(np.mean(off_dist))) / 2
                op = "<"
                ind_name = "abs(rsi-50)"
                correct = sum(1 for v in on_dist if v < threshold) + \
                    sum(1 for v in off_dist if v >= threshold)

            total = len(on_vals) + len(off_vals)
            accuracy = correct / total if total > 0 else 0.0

            classifier.rules.append(ThresholdRule(
                indicator=ind_name,
                operator=op,
                threshold=round(threshold, 4),
                accuracy=round(accuracy, 4),
            ))

        # Sort by accuracy descending
        classifier.rules.sort(key=lambda r: r.accuracy, reverse=True)

        # Compute combined accuracy (all rules must agree for "grid ON")
        if classifier.rules:
            classifier.combined_accuracy = self._evaluate_combined_rules(
                classifier.rules, all_on, all_off,
            )

        return classifier

    def _snapshot_indicators(self, idx: int) -> IndicatorSnapshot | None:
        """Take a snapshot of all indicator values at a given bar index."""
        ind = self.indicators
        adx = ind.adx[idx]
        if np.isnan(adx):
            return None

        rsi = ind.rsi[idx]
        bb_width = ind.bb_width[idx]
        atr = ind.atr[idx]
        ema_9 = ind.ema_9[idx]
        ema_21 = ind.ema_21[idx]
        ema_200 = ind.ema_200[idx]
        plus_di = ind.plus_di[idx]
        minus_di = ind.minus_di[idx]

        # BB width / SMA(BB width, 20)
        bb_sma = _rolling_mean(ind.bb_width, idx, 20)
        bb_width_sma_ratio = bb_width / bb_sma if bb_sma > 0 and not np.isnan(bb_sma) else float("nan")

        # ATR / SMA(ATR, 20)
        atr_sma = ind.sma_atr_20[idx]
        atr_sma_ratio = atr / atr_sma if atr_sma > 0 and not np.isnan(atr_sma) else float("nan")

        # Volume ratio
        vol_sma = ind.sma_volume_20[idx]
        # Use SMA volume at current bar vs 5 bars ago as proxy
        if idx >= 5 and not np.isnan(vol_sma) and vol_sma > 0:
            vol_ratio = ind.sma_volume_20[idx] / ind.sma_volume_20[max(0, idx - 5)]
            if np.isnan(vol_ratio):
                vol_ratio = 1.0
        else:
            vol_ratio = 1.0

        # EMA alignment
        if not any(np.isnan(x) for x in [ema_9, ema_21, ema_200]):
            if ema_9 > ema_21 > ema_200:
                alignment = "bullish"
            elif ema_9 < ema_21 < ema_200:
                alignment = "bearish"
            else:
                alignment = "mixed"
        else:
            alignment = "unknown"

        return IndicatorSnapshot(
            adx=float(adx),
            rsi=float(rsi) if not np.isnan(rsi) else 50.0,
            bb_width=float(bb_width) if not np.isnan(bb_width) else 0.0,
            bb_width_sma_ratio=float(bb_width_sma_ratio),
            atr=float(atr),
            atr_sma_ratio=float(atr_sma_ratio),
            ema_9=float(ema_9) if not np.isnan(ema_9) else 0.0,
            ema_21=float(ema_21) if not np.isnan(ema_21) else 0.0,
            ema_200=float(ema_200) if not np.isnan(ema_200) else 0.0,
            ema_alignment=alignment,
            volume_sma_ratio=float(vol_ratio),
            plus_di=float(plus_di) if not np.isnan(plus_di) else 0.0,
            minus_di=float(minus_di) if not np.isnan(minus_di) else 0.0,
        )

    def _compute_snapshot_means(self, snapshots: list[IndicatorSnapshot]) -> dict[str, float]:
        """Compute mean of each numeric indicator across snapshots."""
        if not snapshots:
            return {}

        fields = [
            "adx", "rsi", "bb_width", "bb_width_sma_ratio",
            "atr", "atr_sma_ratio", "volume_sma_ratio",
            "plus_di", "minus_di",
        ]
        means: dict[str, float] = {}
        for f in fields:
            vals = [getattr(s, f) for s in snapshots if not np.isnan(getattr(s, f))]
            means[f] = round(float(np.mean(vals)), 4) if vals else float("nan")

        return means

    def _evaluate_combined_rules(
        self,
        rules: list[ThresholdRule],
        on_snapshots: list[IndicatorSnapshot],
        off_snapshots: list[IndicatorSnapshot],
    ) -> float:
        """Evaluate combined accuracy of top 3 rules applied together."""
        top_rules = rules[:3]
        correct = 0
        total = 0

        for snap in on_snapshots:
            if self._all_rules_pass(top_rules, snap):
                correct += 1
            total += 1

        for snap in off_snapshots:
            if not self._all_rules_pass(top_rules, snap):
                correct += 1
            total += 1

        return round(correct / total, 4) if total > 0 else 0.0

    def _all_rules_pass(
        self,
        rules: list[ThresholdRule],
        snap: IndicatorSnapshot,
    ) -> bool:
        """Check if all rules pass for a snapshot (predict grid ON)."""
        for rule in rules:
            ind_name = rule.indicator
            if ind_name == "abs(rsi-50)":
                val = abs(snap.rsi - 50)
            else:
                val = getattr(snap, ind_name, float("nan"))

            if np.isnan(val):
                continue

            if rule.operator == "<" and val >= rule.threshold:
                return False
            if rule.operator == ">" and val <= rule.threshold:
                return False

        return True


def _rolling_mean(arr: np.ndarray, idx: int, period: int) -> float:
    """Compute rolling mean at idx over period bars."""
    start = max(0, idx - period + 1)
    window = arr[start:idx + 1]
    valid = window[~np.isnan(window)]
    if len(valid) < period:
        return float("nan")
    return float(np.mean(valid))
