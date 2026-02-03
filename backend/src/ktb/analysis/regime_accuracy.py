"""Analysis 1: Regime detector accuracy vs sweep ground truth.

Runs the existing RegimeDetector bar-by-bar over the full dataset,
then compares its RANGING classifications against actual grid profitability
from the parameter sweep results.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from ktb.indicators.engine import IndicatorResult
from ktb.regime.detector import RegimeDetector
from ktb.regime.types import MarketRegime, RegimeState


@dataclass
class RegimeLabel:
    """Regime classification at a single bar."""

    idx: int
    regime: MarketRegime
    ranging_score: float
    trending_up_score: float
    trending_down_score: float
    high_volatility: bool


@dataclass
class PeriodTruth:
    """Ground truth for one time period from sweep results."""

    period_label: str
    start_idx: int
    end_idx: int
    profitable: bool  # True = grid was profitable in this period
    best_return_pct: float  # Best grid return across all param combos


@dataclass
class AccuracyReport:
    """Confusion matrix and accuracy metrics for regime detector."""

    # Confusion matrix
    true_positive: int = 0   # Detector=RANGING + period profitable
    false_positive: int = 0  # Detector=RANGING + period unprofitable (costly!)
    false_negative: int = 0  # Detector=TRENDING + period profitable (missed gains)
    true_negative: int = 0   # Detector=TRENDING + period unprofitable (correctly off)

    # Per-period details
    period_results: list[dict] = field(default_factory=list)

    # Lag analysis
    avg_lag_candles: float = 0.0  # Average candles from truth transition to detection
    max_lag_candles: int = 0

    # Cost analysis
    fp_cost_usd: float = 0.0  # Estimated $ lost in false positive periods
    fn_cost_usd: float = 0.0  # Estimated $ missed in false negative periods

    @property
    def total(self) -> int:
        return self.true_positive + self.false_positive + self.false_negative + self.true_negative

    @property
    def accuracy(self) -> float:
        return (self.true_positive + self.true_negative) / self.total if self.total > 0 else 0.0

    @property
    def precision(self) -> float:
        """Of all periods where detector said RANGING, what fraction were profitable?"""
        denom = self.true_positive + self.false_positive
        return self.true_positive / denom if denom > 0 else 0.0

    @property
    def recall(self) -> float:
        """Of all profitable periods, what fraction did detector catch as RANGING?"""
        denom = self.true_positive + self.false_negative
        return self.true_positive / denom if denom > 0 else 0.0

    @property
    def f1(self) -> float:
        p, r = self.precision, self.recall
        return 2 * p * r / (p + r) if (p + r) > 0 else 0.0


class RegimeAccuracyAnalyzer:
    """Run regime detector bar-by-bar and compare against sweep ground truth."""

    def __init__(
        self,
        timestamps: np.ndarray,
        opens: np.ndarray,
        highs: np.ndarray,
        lows: np.ndarray,
        closes: np.ndarray,
        volumes: np.ndarray,
        indicators: IndicatorResult,
    ):
        self.timestamps = timestamps
        self.opens = opens
        self.highs = highs
        self.lows = lows
        self.closes = closes
        self.volumes = volumes
        self.indicators = indicators
        self.n_bars = len(timestamps)

    def run_detector(
        self,
        detector_params: dict | None = None,
    ) -> list[RegimeLabel]:
        """Run RegimeDetector candle-by-candle, return regime at each bar.

        Args:
            detector_params: Optional dict of RegimeDetector constructor kwargs.
                             Uses defaults if None.

        Returns:
            List of RegimeLabel, one per bar.
        """
        params = detector_params or {}
        detector = RegimeDetector(**params)
        state = RegimeState()
        labels: list[RegimeLabel] = []

        for i in range(self.n_bars):
            state = detector.update(state, self.indicators, i)
            scores = state.scores
            labels.append(RegimeLabel(
                idx=i,
                regime=state.current,
                ranging_score=scores.ranging,
                trending_up_score=scores.trending_up,
                trending_down_score=scores.trending_down,
                high_volatility=scores.high_volatility,
            ))

        return labels

    def build_ground_truth(
        self,
        sweep_period_results: list[dict],
    ) -> list[PeriodTruth]:
        """Map sweep results to per-period ground truth: profitable or not.

        Args:
            sweep_period_results: List of dicts, each with:
                - period_label: str (e.g. "2021-Q1")
                - start_idx: int
                - end_idx: int
                - best_return_pct: float (best grid return across all param combos)

        Returns:
            List of PeriodTruth sorted by start_idx.
        """
        truths: list[PeriodTruth] = []
        for pr in sweep_period_results:
            truths.append(PeriodTruth(
                period_label=pr["period_label"],
                start_idx=pr["start_idx"],
                end_idx=pr["end_idx"],
                profitable=pr["best_return_pct"] > 0,
                best_return_pct=pr["best_return_pct"],
            ))
        truths.sort(key=lambda t: t.start_idx)
        return truths

    def compare(
        self,
        detector_regimes: list[RegimeLabel],
        ground_truth: list[PeriodTruth],
        capital: float = 1200.0,
    ) -> AccuracyReport:
        """Compare detector's RANGING windows vs actual profitable windows.

        For each ground-truth period:
        - Compute what fraction of bars the detector classified as RANGING
        - If >50% RANGING bars → detector says "grid ON" for this period
        - Compare against ground truth profitable/unprofitable

        Also computes:
        - Lag: how many candles after a period boundary before detector switches
        - Cost: estimated $ impact of misclassifications

        Args:
            detector_regimes: Output from run_detector()
            ground_truth: Output from build_ground_truth()
            capital: Capital per grid run (for cost estimation)

        Returns:
            AccuracyReport with confusion matrix and metrics.
        """
        report = AccuracyReport()

        for truth in ground_truth:
            # Count RANGING bars in this period
            period_regimes = detector_regimes[truth.start_idx:truth.end_idx]
            ranging_bars = sum(
                1 for r in period_regimes if r.regime == MarketRegime.RANGING
            )
            total_bars = len(period_regimes)
            ranging_pct = ranging_bars / total_bars if total_bars > 0 else 0.0

            # Detector says "grid ON" if majority of bars are RANGING
            detector_says_on = ranging_pct > 0.5

            # Compute lag: candles from period start until detector first matches
            # the "correct" regime
            lag = self._compute_lag(period_regimes, truth.profitable)

            period_detail = {
                "period_label": truth.period_label,
                "ranging_pct": round(ranging_pct * 100, 1),
                "detector_says_on": detector_says_on,
                "actually_profitable": truth.profitable,
                "best_return_pct": truth.best_return_pct,
                "lag_candles": lag,
                "total_bars": total_bars,
            }

            if detector_says_on and truth.profitable:
                report.true_positive += 1
                period_detail["classification"] = "TP"
            elif detector_says_on and not truth.profitable:
                report.false_positive += 1
                period_detail["classification"] = "FP"
                # Cost: we ran grid in an unprofitable period
                report.fp_cost_usd += abs(truth.best_return_pct / 100.0) * capital
            elif not detector_says_on and truth.profitable:
                report.false_negative += 1
                period_detail["classification"] = "FN"
                # Cost: we missed a profitable period
                report.fn_cost_usd += (truth.best_return_pct / 100.0) * capital
            else:
                report.true_negative += 1
                period_detail["classification"] = "TN"

            report.period_results.append(period_detail)

        # Compute average lag
        lags = [p["lag_candles"] for p in report.period_results if p["lag_candles"] >= 0]
        if lags:
            report.avg_lag_candles = float(np.mean(lags))
            report.max_lag_candles = max(lags)

        return report

    def _compute_lag(
        self,
        period_regimes: list[RegimeLabel],
        period_profitable: bool,
    ) -> int:
        """Compute lag in candles from period start until detector aligns.

        If period is profitable, we want RANGING → count candles until first RANGING.
        If period is unprofitable, we want TRENDING → count candles until first TRENDING.

        Returns -1 if detector never aligned during the period.
        """
        target = MarketRegime.RANGING if period_profitable else None
        # For unprofitable periods, either TRENDING_UP or TRENDING_DOWN is correct
        for i, r in enumerate(period_regimes):
            if period_profitable and r.regime == MarketRegime.RANGING:
                return i
            if not period_profitable and r.regime != MarketRegime.RANGING:
                return i
        return -1  # Never aligned
