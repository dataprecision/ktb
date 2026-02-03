"""Continuous time-range classifier: find indicator patterns without quarter boundaries.

Instead of aggregating indicators per quarter (artificial 3-month blocks), this:
1. Merges consecutive profitable/unprofitable quarters into continuous RANGES
   (e.g., "2021-Q1 through 2022-Q1 = one profitable stretch")
2. Resamples 5m data to daily/weekly/monthly candles
3. Computes indicators at each timeframe
4. Tests the EMA spread / EMA200 distance thresholds at each timeframe
5. Measures detection lag: how many days before the actual transition
   does the indicator signal fire?

This answers: do we need 5m data for the market predictor, or can we use daily/weekly?
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

import numpy as np

from ktb.indicators.engine import IndicatorEngine, IndicatorResult


@dataclass
class ContinuousRange:
    """A continuous stretch of profitable or unprofitable periods."""

    start_date: datetime
    end_date: datetime
    start_idx: int   # index in 5m array
    end_idx: int     # index in 5m array (exclusive)
    profitable: bool
    quarters: list[str]  # e.g. ["2021-Q1", "2021-Q2", "2021-Q3"]
    duration_days: float = 0.0
    n_bars_5m: int = 0
    avg_return_pct: float = 0.0  # average best return across quarters


@dataclass
class ResampledBar:
    """One bar at a resampled timeframe."""

    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclass
class TimeframeSignal:
    """Indicator signal at a specific timeframe resolution."""

    timeframe: str  # "daily", "weekly", "monthly"
    n_bars: int
    # Per-bar indicator values
    timestamps: list[datetime] = field(default_factory=list, repr=False)
    ema_spread_pct: list[float] = field(default_factory=list, repr=False)  # (ema9-ema21)/ema21
    ema200_dist_pct: list[float] = field(default_factory=list, repr=False)  # (close-ema200)/ema200
    rsi: list[float] = field(default_factory=list, repr=False)

    # Classification results at this timeframe
    ema_spread_threshold: float = 0.0
    ema_spread_accuracy: float = 0.0
    ema200_dist_threshold: float = 0.0
    ema200_dist_accuracy: float = 0.0
    rsi_threshold: float = 0.0
    rsi_accuracy: float = 0.0

    # Lag analysis: how many bars BEFORE the actual transition does the signal fire?
    avg_lead_bars: float = 0.0   # positive = signal leads transition (good)
    avg_lag_bars: float = 0.0    # positive = signal trails transition (bad)
    transition_details: list[dict] = field(default_factory=list)


@dataclass
class ContinuousAnalysisResult:
    """Full result of the continuous analysis."""

    # Continuous profitable/unprofitable ranges
    ranges: list[ContinuousRange] = field(default_factory=list)

    # Signal analysis at each timeframe
    timeframe_signals: list[TimeframeSignal] = field(default_factory=list)

    # Best timeframe recommendation
    best_timeframe: str = ""
    best_indicator: str = ""
    best_accuracy: float = 0.0
    best_avg_lead_days: float = 0.0


class ContinuousClassifier:
    """Analyze profitability patterns across continuous time ranges."""

    def __init__(
        self,
        timestamps: np.ndarray,
        opens: np.ndarray,
        highs: np.ndarray,
        lows: np.ndarray,
        closes: np.ndarray,
        volumes: np.ndarray,
    ):
        self.timestamps = timestamps
        self.opens = opens
        self.highs = highs
        self.lows = lows
        self.closes = closes
        self.volumes = volumes
        self.n_bars = len(timestamps)

    def merge_quarters_to_ranges(
        self,
        quarter_info: list[dict],
    ) -> list[ContinuousRange]:
        """Merge consecutive quarters with same profitability into continuous ranges.

        Args:
            quarter_info: List of dicts with:
                - period_label: str (e.g. "2021-Q1")
                - start_idx: int
                - end_idx: int
                - best_return_pct: float
        """
        if not quarter_info:
            return []

        # Sort by start_idx to ensure chronological order
        sorted_quarters = sorted(quarter_info, key=lambda q: q["start_idx"])

        ranges: list[ContinuousRange] = []
        current_quarters: list[str] = [sorted_quarters[0]["period_label"]]
        current_start_idx = sorted_quarters[0]["start_idx"]
        current_end_idx = sorted_quarters[0]["end_idx"]
        current_profitable = sorted_quarters[0]["best_return_pct"] > 0
        current_returns = [sorted_quarters[0]["best_return_pct"]]

        for q in sorted_quarters[1:]:
            q_profitable = q["best_return_pct"] > 0

            if q_profitable == current_profitable:
                # Same profitability — extend the range
                current_quarters.append(q["period_label"])
                current_end_idx = q["end_idx"]
                current_returns.append(q["best_return_pct"])
            else:
                # Profitability flipped — close current range, start new one
                ts_list = self.timestamps.tolist() if hasattr(self.timestamps[0], 'year') else self.timestamps
                start_dt = ts_list[current_start_idx] if current_start_idx < len(ts_list) else None
                end_dt = ts_list[min(current_end_idx - 1, len(ts_list) - 1)] if current_end_idx > 0 else None

                duration = (end_dt - start_dt).total_seconds() / 86400 if start_dt and end_dt else 0

                ranges.append(ContinuousRange(
                    start_date=start_dt,
                    end_date=end_dt,
                    start_idx=current_start_idx,
                    end_idx=current_end_idx,
                    profitable=current_profitable,
                    quarters=current_quarters,
                    duration_days=round(duration, 1),
                    n_bars_5m=current_end_idx - current_start_idx,
                    avg_return_pct=round(float(np.mean(current_returns)), 2),
                ))

                current_quarters = [q["period_label"]]
                current_start_idx = q["start_idx"]
                current_end_idx = q["end_idx"]
                current_profitable = q_profitable
                current_returns = [q["best_return_pct"]]

        # Close final range
        ts_list = self.timestamps.tolist() if hasattr(self.timestamps[0], 'year') else self.timestamps
        start_dt = ts_list[current_start_idx]
        end_dt = ts_list[min(current_end_idx - 1, len(ts_list) - 1)]
        duration = (end_dt - start_dt).total_seconds() / 86400

        ranges.append(ContinuousRange(
            start_date=start_dt,
            end_date=end_dt,
            start_idx=current_start_idx,
            end_idx=current_end_idx,
            profitable=current_profitable,
            quarters=current_quarters,
            duration_days=round(duration, 1),
            n_bars_5m=current_end_idx - current_start_idx,
            avg_return_pct=round(float(np.mean(current_returns)), 2),
        ))

        return ranges

    def resample(
        self,
        timeframe: str,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        """Resample 5m OHLCV data to a coarser timeframe.

        Args:
            timeframe: "hourly", "daily", "weekly", "monthly"

        Returns:
            timestamps, opens, highs, lows, closes, volumes as numpy arrays
        """
        ts_list = self.timestamps.tolist() if not isinstance(self.timestamps[0], datetime) else list(self.timestamps)

        # Group bars by period
        groups: dict[str, list[int]] = {}
        for i, ts in enumerate(ts_list):
            if timeframe == "hourly":
                key = ts.strftime("%Y-%m-%d %H:00")
            elif timeframe == "daily":
                key = ts.strftime("%Y-%m-%d")
            elif timeframe == "weekly":
                # ISO week
                key = f"{ts.isocalendar()[0]}-W{ts.isocalendar()[1]:02d}"
            elif timeframe == "monthly":
                key = ts.strftime("%Y-%m")
            else:
                raise ValueError(f"Unknown timeframe: {timeframe}")
            if key not in groups:
                groups[key] = []
            groups[key].append(i)

        # Build resampled arrays
        n = len(groups)
        r_ts = np.empty(n, dtype=object)
        r_open = np.empty(n, dtype=np.float64)
        r_high = np.empty(n, dtype=np.float64)
        r_low = np.empty(n, dtype=np.float64)
        r_close = np.empty(n, dtype=np.float64)
        r_volume = np.empty(n, dtype=np.float64)

        for j, (key, indices) in enumerate(groups.items()):
            r_ts[j] = ts_list[indices[0]]
            r_open[j] = self.opens[indices[0]]
            r_high[j] = float(np.max(self.highs[indices]))
            r_low[j] = float(np.min(self.lows[indices]))
            r_close[j] = self.closes[indices[-1]]
            r_volume[j] = float(np.sum(self.volumes[indices]))

        return r_ts, r_open, r_high, r_low, r_close, r_volume

    def analyze_timeframe(
        self,
        timeframe: str,
        ranges: list[ContinuousRange],
        ema_spread_threshold: float = -0.000017,
        ema200_dist_threshold: float = -0.000260,
        rsi_threshold: float = 50.075,
    ) -> TimeframeSignal:
        """Compute indicators at a given timeframe and test thresholds.

        For each bar at the resampled timeframe, compute:
        - EMA9/EMA21 spread → compare to threshold
        - Price distance from EMA200 → compare to threshold
        - RSI → compare to threshold

        Then check: does the signal match the actual profitability at each bar?
        Also measure lead/lag at transition points.
        """
        # Resample
        ts_arr, opens, highs, lows, closes, volumes = self.resample(timeframe)

        # Compute indicators on resampled data
        engine = IndicatorEngine()
        indicators = engine.compute_full(opens, highs, lows, closes, volumes)

        n = len(ts_arr)

        # Build per-bar ground truth (profitable or not) from ranges
        # Map each resampled bar to the continuous range it falls in
        bar_profitable = np.full(n, False)
        bar_in_range = np.full(n, False)

        for r in ranges:
            for i in range(n):
                bar_ts = ts_arr[i]
                if r.start_date <= bar_ts <= r.end_date:
                    bar_profitable[i] = r.profitable
                    bar_in_range[i] = True

        # Compute indicator series
        ema9 = indicators.ema_9
        ema21 = indicators.ema_21
        ema200 = indicators.ema_200
        rsi = indicators.rsi

        # EMA spread: (ema9 - ema21) / ema21
        ema_spread = np.full(n, np.nan)
        valid_ema = ~np.isnan(ema9) & ~np.isnan(ema21) & (ema21 > 0)
        ema_spread[valid_ema] = (ema9[valid_ema] - ema21[valid_ema]) / ema21[valid_ema]

        # EMA200 distance: (close - ema200) / ema200
        ema200_dist = np.full(n, np.nan)
        valid_200 = ~np.isnan(ema200) & (ema200 > 0)
        ema200_dist[valid_200] = (closes[valid_200] - ema200[valid_200]) / ema200[valid_200]

        # Find optimal thresholds for this timeframe
        # Test the quarter-level thresholds AND search for better ones
        best_ema_spread_thresh, best_ema_spread_acc = self._find_best_threshold(
            ema_spread, bar_profitable, bar_in_range, ">", ema_spread_threshold,
        )
        best_ema200_dist_thresh, best_ema200_dist_acc = self._find_best_threshold(
            ema200_dist, bar_profitable, bar_in_range, ">", ema200_dist_threshold,
        )
        best_rsi_thresh, best_rsi_acc = self._find_best_threshold(
            rsi, bar_profitable, bar_in_range, ">", rsi_threshold,
        )

        # Measure lead/lag at transition points
        transition_details = self._measure_transitions(
            ts_arr, ema_spread, best_ema_spread_thresh, ranges, timeframe,
        )

        # Compute average lead/lag
        leads = [t["lead_bars"] for t in transition_details if t["lead_bars"] is not None]
        avg_lead = float(np.mean(leads)) if leads else 0.0

        signal = TimeframeSignal(
            timeframe=timeframe,
            n_bars=n,
            timestamps=list(ts_arr),
            ema_spread_pct=list(ema_spread),
            ema200_dist_pct=list(ema200_dist),
            rsi=list(rsi),
            ema_spread_threshold=best_ema_spread_thresh,
            ema_spread_accuracy=best_ema_spread_acc,
            ema200_dist_threshold=best_ema200_dist_thresh,
            ema200_dist_accuracy=best_ema200_dist_acc,
            rsi_threshold=best_rsi_thresh,
            rsi_accuracy=best_rsi_acc,
            avg_lead_bars=avg_lead,
            transition_details=transition_details,
        )

        return signal

    def _find_best_threshold(
        self,
        values: np.ndarray,
        profitable: np.ndarray,
        in_range: np.ndarray,
        op: str,
        seed_threshold: float,
    ) -> tuple[float, float]:
        """Find the threshold that maximizes accuracy for this indicator.

        Tests the seed (from quarter classifier) plus a range around it.
        """
        valid = ~np.isnan(values) & in_range
        if np.sum(valid) == 0:
            return seed_threshold, 0.0

        v = values[valid]
        p = profitable[valid]

        # Candidate thresholds: seed + percentiles of the data
        candidates = {seed_threshold}
        for pctile in [10, 20, 30, 40, 50, 60, 70, 80, 90]:
            candidates.add(float(np.percentile(v, pctile)))

        # Also try midpoints between profitable and unprofitable means
        if np.any(p) and np.any(~p):
            mean_on = float(np.mean(v[p]))
            mean_off = float(np.mean(v[~p]))
            candidates.add(mean_on)
            candidates.add(mean_off)
            candidates.add((mean_on + mean_off) / 2)

        best_thresh = seed_threshold
        best_acc = 0.0

        for thresh in candidates:
            if op == ">":
                predicted = v > thresh
            else:
                predicted = v < thresh

            correct = predicted == p
            acc = float(np.sum(correct)) / len(correct)

            if acc > best_acc:
                best_acc = acc
                best_thresh = thresh

        return round(best_thresh, 6), round(best_acc, 4)

    def _measure_transitions(
        self,
        ts_arr: np.ndarray,
        indicator: np.ndarray,
        threshold: float,
        ranges: list[ContinuousRange],
        timeframe: str,
    ) -> list[dict]:
        """Measure how many bars before/after each range transition the indicator signal fires.

        For each transition between profitable and unprofitable:
        - Find the actual transition date (from ranges)
        - Find when the indicator crosses the threshold
        - Compute lead (signal before transition = good) or lag (signal after = bad)
        """
        details = []
        n = len(ts_arr)

        for i in range(len(ranges) - 1):
            r_current = ranges[i]
            r_next = ranges[i + 1]

            transition_date = r_next.start_date
            going_profitable = r_next.profitable  # True = entering profitable period

            # Find the bar index closest to the transition date
            transition_idx = None
            for j in range(n):
                if ts_arr[j] >= transition_date:
                    transition_idx = j
                    break

            if transition_idx is None:
                continue

            # Find when the indicator signal actually changes
            # Look in a window around the transition
            window = min(n // 4, 200)  # Look up to 200 bars around
            start_look = max(0, transition_idx - window)
            end_look = min(n, transition_idx + window)

            signal_change_idx = None
            for j in range(start_look, end_look - 1):
                if np.isnan(indicator[j]) or np.isnan(indicator[j + 1]):
                    continue
                if going_profitable:
                    # Looking for indicator crossing ABOVE threshold
                    if indicator[j] <= threshold < indicator[j + 1]:
                        signal_change_idx = j + 1
                        break
                else:
                    # Looking for indicator crossing BELOW threshold
                    if indicator[j] > threshold >= indicator[j + 1]:
                        signal_change_idx = j + 1
                        break

            lead_bars = None
            lead_days = None
            if signal_change_idx is not None and transition_idx is not None:
                lead_bars = transition_idx - signal_change_idx  # positive = signal leads
                if hasattr(ts_arr[0], 'year'):
                    lead_days = (ts_arr[transition_idx] - ts_arr[signal_change_idx]).total_seconds() / 86400
                else:
                    lead_days = lead_bars  # fallback

            details.append({
                "transition_date": str(transition_date),
                "direction": "→ profitable" if going_profitable else "→ unprofitable",
                "signal_change_idx": signal_change_idx,
                "transition_idx": transition_idx,
                "lead_bars": lead_bars,
                "lead_days": round(lead_days, 1) if lead_days is not None else None,
            })

        return details

    def analyze_rolling_windows(
        self,
        ranges: list[ContinuousRange],
        windows: list[int] | None = None,
    ) -> list[dict]:
        """Test rolling-average smoothing of daily indicators.

        The quarterly classifier achieves 100% accuracy because it averages over ~90 days.
        Raw daily is ~67% because of noise. This finds the sweet spot.

        Computes daily indicators, then applies rolling average with window sizes
        of 7, 14, 30, 60, 90 days. Tests accuracy at each.

        Args:
            ranges: Continuous profitable/unprofitable ranges
            windows: Rolling window sizes in days (default: [7, 14, 30, 60, 90])

        Returns:
            List of dicts with window size, indicator, threshold, accuracy
        """
        if windows is None:
            windows = [7, 14, 30, 60, 90]

        # Resample to daily
        ts_arr, opens, highs, lows, closes, volumes = self.resample("daily")

        # Compute indicators on daily data
        engine = IndicatorEngine()
        indicators = engine.compute_full(opens, highs, lows, closes, volumes)

        n = len(ts_arr)

        # Build per-bar ground truth
        bar_profitable = np.full(n, False)
        bar_in_range = np.full(n, False)
        for r in ranges:
            for i in range(n):
                if r.start_date <= ts_arr[i] <= r.end_date:
                    bar_profitable[i] = r.profitable
                    bar_in_range[i] = True

        # Raw daily indicators
        ema9 = indicators.ema_9
        ema21 = indicators.ema_21
        ema200 = indicators.ema_200
        rsi_vals = indicators.rsi

        # EMA spread
        ema_spread = np.full(n, np.nan)
        valid_ema = ~np.isnan(ema9) & ~np.isnan(ema21) & (ema21 > 0)
        ema_spread[valid_ema] = (ema9[valid_ema] - ema21[valid_ema]) / ema21[valid_ema]

        # EMA200 distance
        ema200_dist = np.full(n, np.nan)
        valid_200 = ~np.isnan(ema200) & (ema200 > 0)
        ema200_dist[valid_200] = (closes[valid_200] - ema200[valid_200]) / ema200[valid_200]

        results = []

        # Test raw daily first (window=1)
        for ind_name, ind_values in [
            ("ema_spread", ema_spread),
            ("ema200_dist", ema200_dist),
            ("rsi", rsi_vals),
        ]:
            seed = {"ema_spread": -0.000017, "ema200_dist": -0.000260, "rsi": 50.075}[ind_name]
            thresh, acc = self._find_best_threshold(
                ind_values, bar_profitable, bar_in_range, ">", seed,
            )
            results.append({
                "window_days": 1,
                "indicator": ind_name,
                "threshold": thresh,
                "accuracy": acc,
            })

        # Test each rolling window
        for window in windows:
            for ind_name, ind_values in [
                ("ema_spread", ema_spread),
                ("ema200_dist", ema200_dist),
                ("rsi", rsi_vals),
            ]:
                # Apply rolling average
                smoothed = self._rolling_mean(ind_values, window)

                seed = {"ema_spread": -0.000017, "ema200_dist": -0.000260, "rsi": 50.075}[ind_name]
                thresh, acc = self._find_best_threshold(
                    smoothed, bar_profitable, bar_in_range, ">", seed,
                )
                results.append({
                    "window_days": window,
                    "indicator": ind_name,
                    "threshold": thresh,
                    "accuracy": acc,
                })

        return results

    @staticmethod
    def _rolling_mean(values: np.ndarray, window: int) -> np.ndarray:
        """Compute rolling mean, preserving NaN structure."""
        n = len(values)
        result = np.full(n, np.nan)
        for i in range(window - 1, n):
            chunk = values[i - window + 1: i + 1]
            valid = chunk[~np.isnan(chunk)]
            if len(valid) >= window // 2:  # Need at least half the window
                result[i] = float(np.mean(valid))
        return result

    def run_full_analysis(
        self,
        quarter_info: list[dict],
    ) -> ContinuousAnalysisResult:
        """Run the complete continuous analysis.

        1. Merge quarters into continuous ranges
        2. Analyze at daily, weekly, monthly timeframes
        3. Test rolling windows on daily data
        4. Find the best timeframe and indicator
        """
        result = ContinuousAnalysisResult()

        # Step 1: Merge quarters into continuous ranges
        result.ranges = self.merge_quarters_to_ranges(quarter_info)

        # Step 2: Analyze each timeframe
        for tf in ["daily", "weekly", "monthly"]:
            signal = self.analyze_timeframe(tf, result.ranges)
            result.timeframe_signals.append(signal)

        # Step 3: Find the best timeframe / indicator combination
        best_acc = 0.0
        for signal in result.timeframe_signals:
            for indicator, acc, thresh in [
                ("ema_spread", signal.ema_spread_accuracy, signal.ema_spread_threshold),
                ("ema200_dist", signal.ema200_dist_accuracy, signal.ema200_dist_threshold),
                ("rsi", signal.rsi_accuracy, signal.rsi_threshold),
            ]:
                if acc > best_acc:
                    best_acc = acc
                    result.best_timeframe = signal.timeframe
                    result.best_indicator = indicator
                    result.best_accuracy = acc

        # Compute best lead time in days
        for signal in result.timeframe_signals:
            if signal.timeframe == result.best_timeframe:
                leads = [
                    t["lead_days"] for t in signal.transition_details
                    if t["lead_days"] is not None
                ]
                result.best_avg_lead_days = float(np.mean(leads)) if leads else 0.0

        return result
