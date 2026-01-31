"""Backtest performance metrics computation."""

from dataclasses import dataclass

import numpy as np


@dataclass
class BacktestMetrics:
    """Computed performance metrics for a backtest run."""

    total_return_pct: float
    annualized_return_pct: float
    sharpe_ratio: float
    sortino_ratio: float
    max_drawdown_pct: float
    max_drawdown_duration_bars: int
    win_rate: float
    profit_factor: float
    avg_win: float
    avg_loss: float
    calmar_ratio: float
    total_trades: int
    total_fees: float
    final_equity: float


def compute_metrics(
    equity_curve: list[float],
    trade_pnls: list[float],
    total_fees: float,
    bars_per_year: float = 365 * 6,  # 4h candles per year
) -> BacktestMetrics:
    """Compute all performance metrics.

    Args:
        equity_curve: List of equity values at each bar
        trade_pnls: List of PnL for each closed trade
        total_fees: Total fees paid
        bars_per_year: Number of bars in a year (for annualization)
    """
    eq = np.array(equity_curve, dtype=np.float64)
    if len(eq) < 2:
        return BacktestMetrics(
            total_return_pct=0, annualized_return_pct=0, sharpe_ratio=0,
            sortino_ratio=0, max_drawdown_pct=0, max_drawdown_duration_bars=0,
            win_rate=0, profit_factor=0, avg_win=0, avg_loss=0, calmar_ratio=0,
            total_trades=0, total_fees=total_fees, final_equity=eq[-1] if len(eq) else 0,
        )

    # Returns
    returns = np.diff(eq) / eq[:-1]
    total_return = (eq[-1] - eq[0]) / eq[0]

    # Annualized return
    n_bars = len(eq) - 1
    years = n_bars / bars_per_year
    if years > 0 and total_return > -1:
        ann_return = (1 + total_return) ** (1 / max(years, 0.01)) - 1
    elif total_return <= -1:
        ann_return = -1.0  # Total loss
    else:
        ann_return = 0.0

    # Sharpe ratio (annualized)
    if len(returns) > 1 and np.std(returns) > 0:
        sharpe = (np.mean(returns) / np.std(returns)) * np.sqrt(bars_per_year)
    else:
        sharpe = 0.0

    # Sortino ratio (annualized)
    downside = returns[returns < 0]
    if len(downside) > 0 and np.std(downside) > 0:
        sortino = (np.mean(returns) / np.std(downside)) * np.sqrt(bars_per_year)
    else:
        sortino = 0.0

    # Max drawdown
    cummax = np.maximum.accumulate(eq)
    drawdowns = (eq - cummax) / cummax
    max_dd = float(np.min(drawdowns))

    # Max drawdown duration
    dd_duration = 0
    max_dd_dur = 0
    for i in range(len(eq)):
        if eq[i] < cummax[i]:
            dd_duration += 1
            max_dd_dur = max(max_dd_dur, dd_duration)
        else:
            dd_duration = 0

    # Trade statistics
    pnls = np.array(trade_pnls) if trade_pnls else np.array([])
    wins = pnls[pnls > 0] if len(pnls) > 0 else np.array([])
    losses = pnls[pnls < 0] if len(pnls) > 0 else np.array([])

    win_rate = len(wins) / len(pnls) if len(pnls) > 0 else 0
    avg_win = float(np.mean(wins)) if len(wins) > 0 else 0
    avg_loss = float(np.mean(losses)) if len(losses) > 0 else 0
    gross_profit = float(np.sum(wins)) if len(wins) > 0 else 0
    gross_loss = abs(float(np.sum(losses))) if len(losses) > 0 else 0
    profit_factor = gross_profit / gross_loss if gross_loss > 0 else float("inf")

    # Calmar ratio
    if max_dd != 0 and not np.isnan(ann_return):
        calmar = ann_return / abs(max_dd)
    else:
        calmar = 0.0

    return BacktestMetrics(
        total_return_pct=round(total_return * 100, 2),
        annualized_return_pct=round(ann_return * 100, 2),
        sharpe_ratio=round(float(sharpe), 2),
        sortino_ratio=round(float(sortino), 2),
        max_drawdown_pct=round(max_dd * 100, 2),
        max_drawdown_duration_bars=max_dd_dur,
        win_rate=round(win_rate * 100, 2),
        profit_factor=round(profit_factor, 2),
        avg_win=round(avg_win, 2),
        avg_loss=round(avg_loss, 2),
        calmar_ratio=round(calmar, 2),
        total_trades=len(pnls),
        total_fees=round(total_fees, 2),
        final_equity=round(float(eq[-1]), 2),
    )
