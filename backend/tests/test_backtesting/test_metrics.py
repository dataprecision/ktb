"""Tests for backtest metrics computation."""

import pytest

from ktb.backtesting.metrics import BacktestMetrics, compute_metrics


class TestComputeMetrics:
    def test_basic_metrics(self):
        equity = [1000, 1010, 1020, 1015, 1030, 1050]
        pnls = [10, 10, -5, 15, 20]
        metrics = compute_metrics(equity, pnls, total_fees=5.0)

        assert metrics.total_return_pct == 5.0  # (1050-1000)/1000
        assert metrics.total_trades == 5
        assert metrics.total_fees == 5.0
        assert metrics.final_equity == 1050

    def test_win_rate_calculation(self):
        pnls = [10, 20, -5, 15, -10]
        metrics = compute_metrics([1000, 1010, 1030, 1025, 1040, 1030], pnls, 0)
        assert metrics.win_rate == 60.0  # 3/5 = 60%

    def test_profit_factor(self):
        pnls = [100, 50, -25, -25]
        metrics = compute_metrics([1000, 1100, 1150, 1125, 1100], pnls, 0)
        assert metrics.profit_factor == 3.0  # 150/50

    def test_max_drawdown(self):
        equity = [1000, 1100, 1050, 1000, 1150]
        metrics = compute_metrics(equity, [100, -50, -50, 150], 0)
        # Peak at 1100, trough at 1000 = -9.09%
        assert metrics.max_drawdown_pct == pytest.approx(-9.09, abs=0.1)

    def test_short_equity_curve(self):
        metrics = compute_metrics([1000], [], 0)
        assert metrics.total_return_pct == 0
        assert metrics.sharpe_ratio == 0

    def test_no_trades(self):
        metrics = compute_metrics([1000, 1000, 1000], [], 0)
        assert metrics.win_rate == 0
        assert metrics.total_trades == 0
        # No losses means infinite profit factor
        assert metrics.profit_factor == float("inf")

    def test_all_winning_trades(self):
        pnls = [10, 20, 30]
        metrics = compute_metrics([1000, 1010, 1030, 1060], pnls, 0)
        assert metrics.win_rate == 100.0
        assert metrics.profit_factor == float("inf")

    def test_sharpe_ratio_sign(self):
        # Positive equity growth -> positive Sharpe
        equity = [1000 + i * 10 for i in range(100)]
        metrics = compute_metrics(equity, [10] * 99, 0)
        assert metrics.sharpe_ratio > 0

        # Negative equity growth -> negative Sharpe
        equity = [1000 - i * 10 for i in range(50)]
        metrics = compute_metrics(equity, [-10] * 49, 0)
        assert metrics.sharpe_ratio < 0
