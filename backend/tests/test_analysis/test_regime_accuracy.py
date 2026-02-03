"""Tests for regime accuracy analyzer."""

from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from ktb.analysis.regime_accuracy import (
    AccuracyReport,
    PeriodTruth,
    RegimeAccuracyAnalyzer,
    RegimeLabel,
)
from ktb.indicators.engine import IndicatorEngine
from ktb.regime.types import MarketRegime


def _make_candle_data(n: int = 600, start_year: int = 2023):
    """Generate synthetic OHLCV data spanning multiple quarters."""
    np.random.seed(42)
    start = datetime(start_year, 1, 1, tzinfo=timezone.utc)
    timestamps = [start + timedelta(hours=4 * i) for i in range(n)]

    returns = np.random.normal(0, 0.015, n)
    closes = np.zeros(n)
    closes[0] = 50000.0
    for i in range(1, n):
        closes[i] = closes[i - 1] * (1 + returns[i])

    noise = np.random.uniform(0.001, 0.01, n)
    opens = closes * (1 + np.random.normal(0, 0.003, n))
    highs = np.maximum(opens, closes) * (1 + noise)
    lows = np.minimum(opens, closes) * (1 - noise)
    volumes = np.random.uniform(100, 1000, n)

    return timestamps, opens, highs, lows, closes, volumes


@pytest.fixture
def analyzer():
    """Create a RegimeAccuracyAnalyzer with synthetic data."""
    timestamps, opens, highs, lows, closes, volumes = _make_candle_data(600)
    ts_arr = np.array(timestamps)
    engine = IndicatorEngine()
    indicators = engine.compute_full(opens, highs, lows, closes, volumes)
    return RegimeAccuracyAnalyzer(ts_arr, opens, highs, lows, closes, volumes, indicators)


class TestRunDetector:
    def test_returns_labels_for_all_bars(self, analyzer):
        labels = analyzer.run_detector()
        assert len(labels) == analyzer.n_bars

    def test_labels_have_valid_regime(self, analyzer):
        labels = analyzer.run_detector()
        for label in labels:
            assert isinstance(label.regime, MarketRegime)
            assert isinstance(label.idx, int)

    def test_custom_params(self, analyzer):
        labels = analyzer.run_detector(detector_params={
            "switch_to_threshold": 60,
            "stay_threshold": 25,
        })
        assert len(labels) == analyzer.n_bars

    def test_scores_are_numeric(self, analyzer):
        labels = analyzer.run_detector()
        for label in labels:
            assert isinstance(label.ranging_score, float)
            assert isinstance(label.trending_up_score, float)
            assert isinstance(label.trending_down_score, float)
            assert isinstance(label.high_volatility, bool)


class TestBuildGroundTruth:
    def test_builds_from_sweep_results(self, analyzer):
        sweep_results = [
            {"period_label": "2023-Q1", "start_idx": 0, "end_idx": 200, "best_return_pct": 5.0},
            {"period_label": "2023-Q2", "start_idx": 200, "end_idx": 400, "best_return_pct": -3.0},
            {"period_label": "2023-Q3", "start_idx": 400, "end_idx": 600, "best_return_pct": 2.0},
        ]
        truth = analyzer.build_ground_truth(sweep_results)

        assert len(truth) == 3
        assert truth[0].profitable is True
        assert truth[1].profitable is False
        assert truth[2].profitable is True

    def test_sorted_by_start_idx(self, analyzer):
        sweep_results = [
            {"period_label": "Q2", "start_idx": 200, "end_idx": 400, "best_return_pct": 1.0},
            {"period_label": "Q1", "start_idx": 0, "end_idx": 200, "best_return_pct": -1.0},
        ]
        truth = analyzer.build_ground_truth(sweep_results)
        assert truth[0].start_idx < truth[1].start_idx


class TestCompare:
    def test_confusion_matrix_sums_to_total(self, analyzer):
        labels = analyzer.run_detector()
        sweep_results = [
            {"period_label": "2023-Q1", "start_idx": 0, "end_idx": 200, "best_return_pct": 5.0},
            {"period_label": "2023-Q2", "start_idx": 200, "end_idx": 400, "best_return_pct": -3.0},
        ]
        truth = analyzer.build_ground_truth(sweep_results)
        report = analyzer.compare(labels, truth)

        assert report.total == 2
        assert report.true_positive + report.false_positive + report.false_negative + report.true_negative == 2

    def test_accuracy_between_0_and_1(self, analyzer):
        labels = analyzer.run_detector()
        sweep_results = [
            {"period_label": "2023-Q1", "start_idx": 0, "end_idx": 200, "best_return_pct": 5.0},
            {"period_label": "2023-Q2", "start_idx": 200, "end_idx": 400, "best_return_pct": -3.0},
        ]
        truth = analyzer.build_ground_truth(sweep_results)
        report = analyzer.compare(labels, truth)

        assert 0.0 <= report.accuracy <= 1.0
        assert 0.0 <= report.precision <= 1.0
        assert 0.0 <= report.recall <= 1.0
        assert 0.0 <= report.f1 <= 1.0

    def test_period_results_have_details(self, analyzer):
        labels = analyzer.run_detector()
        sweep_results = [
            {"period_label": "2023-Q1", "start_idx": 0, "end_idx": 200, "best_return_pct": 5.0},
        ]
        truth = analyzer.build_ground_truth(sweep_results)
        report = analyzer.compare(labels, truth)

        assert len(report.period_results) == 1
        pr = report.period_results[0]
        assert "period_label" in pr
        assert "classification" in pr
        assert pr["classification"] in ("TP", "FP", "FN", "TN")

    def test_empty_truth(self, analyzer):
        labels = analyzer.run_detector()
        report = analyzer.compare(labels, [])
        assert report.total == 0
        assert report.accuracy == 0.0


class TestAccuracyReport:
    def test_properties_with_zeros(self):
        report = AccuracyReport()
        assert report.total == 0
        assert report.accuracy == 0.0
        assert report.precision == 0.0
        assert report.recall == 0.0
        assert report.f1 == 0.0

    def test_perfect_accuracy(self):
        report = AccuracyReport(true_positive=5, true_negative=5)
        assert report.accuracy == 1.0
        assert report.precision == 1.0
        assert report.recall == 1.0
        assert report.f1 == 1.0

    def test_all_false_positives(self):
        report = AccuracyReport(false_positive=10)
        assert report.precision == 0.0
