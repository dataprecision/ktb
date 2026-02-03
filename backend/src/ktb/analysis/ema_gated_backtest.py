"""Signal-gated grid backtest.

Uses the actual signal discovered by the quarter classifier:
- Rolling 90-day average of (EMA9 - EMA21) / EMA21 on daily candles
- Grid ON when this rolling average > ~0 (threshold: -0.000017)
- This is what got 100% accuracy at quarter level

Also tests multiple rolling windows and check frequencies to find
the best accuracy-vs-responsiveness trade-off.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

import numpy as np

from ktb.backtesting.metrics import BacktestMetrics, compute_metrics
from ktb.backtesting.simulated_exchange import SimulatedExchange
from ktb.indicators.engine import IndicatorEngine, IndicatorResult
from ktb.strategies.grid import GridStrategy
from ktb.sweep.grid_backtest import GridSweepParams


@dataclass
class GatedPeriod:
    """One contiguous ON or OFF segment."""

    state: str  # "ON" or "OFF"
    start_ts: datetime
    end_ts: datetime
    duration_days: float
    start_equity: float
    end_equity: float
    return_pct: float
    annualized_return_pct: float
    btc_start_price: float
    btc_end_price: float
    btc_return_pct: float
    trades: int


@dataclass
class GatedBacktestResult:
    """Result of a signal-gated backtest."""

    signal_name: str
    rolling_window_days: int
    check_frequency: str  # "daily" or "weekly"
    threshold: float

    metrics: BacktestMetrics
    grid_on_pct: float
    num_switches: int
    total_bars: int
    equity_curve: list[float]

    # Period-level breakdown
    periods: list[GatedPeriod] = field(default_factory=list)

    # Comparison
    ungated_metrics: BacktestMetrics | None = None


def run_gated_backtest(
    symbol: str,
    timestamps_5m: np.ndarray,
    opens_5m: np.ndarray,
    highs_5m: np.ndarray,
    lows_5m: np.ndarray,
    closes_5m: np.ndarray,
    volumes_5m: np.ndarray,
    indicators_5m: IndicatorResult,
    grid_params: GridSweepParams,
    capital: float = 1200.0,
    signal_name: str = "ema_spread",
    rolling_window_days: int = 90,
    check_frequency: str = "weekly",
    threshold: float = -0.000017,
    also_run_ungated: bool = False,
    warmup_bars: int = 0,
) -> GatedBacktestResult:
    """Run signal-gated grid backtest on 5m data.

    The signal is computed on daily-resampled data, smoothed with a rolling
    window, and checked at the specified frequency. Grid is ON when the
    smoothed signal > threshold.

    Args:
        signal_name: "ema_spread" = (EMA9-EMA21)/EMA21, or "ema200_dist" = (close-EMA200)/EMA200
        rolling_window_days: Days to average the signal over (90 = what quarter classifier used)
        check_frequency: "daily" or "weekly" — how often to re-evaluate
        threshold: Signal threshold (grid ON when above this)
        warmup_bars: Number of leading bars used only for signal warmup.
            The backtest simulation runs on ALL bars (so the grid state is
            correct), but metrics/equity/periods are only tracked from
            bar ``warmup_bars`` onwards.
    """
    n = len(timestamps_5m)
    measure_n = n - warmup_bars  # bars that count for metrics

    # Step 1: Resample to daily, compute signal, apply rolling window
    # Signal sees ALL data including warmup → EMAs and rolling windows are warm
    gate_signal = _compute_gated_signal(
        timestamps_5m, opens_5m, highs_5m, lows_5m, closes_5m, volumes_5m,
        signal_name=signal_name,
        rolling_window_days=rolling_window_days,
        check_frequency=check_frequency,
        threshold=threshold,
    )

    # Step 2: Run gated backtest
    exchange = SimulatedExchange(capital)
    grid = GridStrategy(
        symbol=symbol,
        capital=capital,
        grid_range_pct=grid_params.grid_range_pct,
        num_levels=grid_params.num_levels,
        recalibrate_hours=grid_params.recalibrate_hours,
        recalibrate_shift_pct=grid_params.recalibrate_shift_pct,
        stop_loss_pct=grid_params.stop_loss_pct,
        min_range_pct=grid_params.min_range_pct,
        max_range_pct=grid_params.max_range_pct,
        atr_range_mult=grid_params.atr_range_mult,
    )

    grid_active = False
    grid_on_bars = 0
    num_switches = 0
    equity_curve: list[float] = []
    trade_pnls: list[float] = []

    # Period tracking (only from measurement start)
    periods: list[GatedPeriod] = []
    period_start_idx = warmup_bars
    period_start_equity = capital
    period_trades = 0

    # Determine initial signal state at measurement start
    # (signal is already computed for all bars including warmup)
    initial_signal_on = bool(gate_signal[warmup_bars]) if warmup_bars < n else False
    current_state = "ON" if initial_signal_on else "OFF"

    # Exchange and grid start fresh at measurement boundary
    # but the signal is already warm
    for i in range(warmup_bars, n):
        ts = timestamps_5m[i]
        if isinstance(ts, np.datetime64):
            ts = ts.astype("datetime64[ms]").astype(datetime)
        o = opens_5m[i]
        h = highs_5m[i]
        l = lows_5m[i]
        c = closes_5m[i]
        v = volumes_5m[i]

        should_be_active = gate_signal[i]

        # First bar: activate grid if signal says ON
        if i == warmup_bars and should_be_active:
            grid.activate()
            grid_active = True

        elif should_be_active and not grid_active:
            # Close OFF period
            if i > warmup_bars:
                _close_period(
                    periods, current_state, timestamps_5m, closes_5m,
                    period_start_idx, i, period_start_equity,
                    equity_curve[-1] if equity_curve else capital,
                    period_trades,
                )
            period_start_idx = i
            period_start_equity = equity_curve[-1] if equity_curve else capital
            period_trades = 0
            current_state = "ON"
            num_switches += 1

            grid.activate()
            grid_active = True

        elif not should_be_active and grid_active:
            # Close ON period
            if i > warmup_bars:
                _close_period(
                    periods, current_state, timestamps_5m, closes_5m,
                    period_start_idx, i, period_start_equity,
                    equity_curve[-1] if equity_curve else capital,
                    period_trades,
                )
            period_start_idx = i
            period_start_equity = equity_curve[-1] if equity_curve else capital
            period_trades = 0
            current_state = "OFF"
            num_switches += 1

            exchange.cancel_strategy_orders("grid")
            grid.deactivate()
            grid_active = False

        if grid_active:
            grid_on_bars += 1

        fills = exchange.process_candle(symbol, ts, o, h, l, c)
        for fill in fills:
            reactive_orders = grid.on_fill(fill)
            for order in reactive_orders:
                exchange.place_order(order)
            if fill.pnl != 0:
                trade_pnls.append(fill.pnl)
                period_trades += 1

        if grid_active:
            orders = grid.on_candle(i, ts, o, h, l, c, v, indicators_5m)
            if orders:
                exchange.cancel_strategy_orders("grid")
                for order in orders:
                    exchange.place_order(order)

        equity = exchange.get_equity({symbol: c})
        equity_curve.append(equity)

    # Close final period
    if measure_n > 0:
        _close_period(
            periods, current_state, timestamps_5m, closes_5m,
            period_start_idx, n - 1, period_start_equity,
            equity_curve[-1],
            period_trades,
        )

    metrics = compute_metrics(
        equity_curve,
        trade_pnls,
        exchange.total_fees,
        bars_per_year=105_120,
    )

    result = GatedBacktestResult(
        signal_name=signal_name,
        rolling_window_days=rolling_window_days,
        check_frequency=check_frequency,
        threshold=threshold,
        metrics=metrics,
        grid_on_pct=round(grid_on_bars / measure_n * 100, 2) if measure_n > 0 else 0.0,
        num_switches=num_switches,
        total_bars=measure_n,
        equity_curve=equity_curve,
        periods=periods,
    )

    if also_run_ungated:
        result.ungated_metrics = _run_ungated(
            symbol, timestamps_5m, opens_5m, highs_5m, lows_5m, closes_5m,
            volumes_5m, indicators_5m, grid_params, capital,
            warmup_bars=warmup_bars,
        )

    return result


def _close_period(
    periods: list[GatedPeriod],
    state: str,
    timestamps: np.ndarray,
    closes: np.ndarray,
    start_idx: int,
    end_idx: int,
    start_equity: float,
    end_equity: float,
    trades: int,
) -> None:
    """Close a period and append to the list."""
    start_ts = timestamps[start_idx]
    end_ts = timestamps[end_idx]

    if isinstance(start_ts, np.datetime64):
        start_ts = start_ts.astype("datetime64[ms]").astype(datetime)
    if isinstance(end_ts, np.datetime64):
        end_ts = end_ts.astype("datetime64[ms]").astype(datetime)

    duration = (end_ts - start_ts).total_seconds() / 86400
    if duration < 0.01:
        return  # skip trivially short periods

    ret_pct = ((end_equity - start_equity) / start_equity * 100) if start_equity > 0 else 0.0

    # Annualize: (1 + r)^(365/days) - 1
    if duration > 0 and start_equity > 0 and end_equity > 0:
        ratio = end_equity / start_equity
        ann = (ratio ** (365.0 / duration) - 1) * 100
    else:
        ann = 0.0

    btc_start = float(closes[start_idx])
    btc_end = float(closes[end_idx])
    btc_ret = ((btc_end - btc_start) / btc_start * 100) if btc_start > 0 else 0.0

    periods.append(GatedPeriod(
        state=state,
        start_ts=start_ts,
        end_ts=end_ts,
        duration_days=round(duration, 1),
        start_equity=round(start_equity, 2),
        end_equity=round(end_equity, 2),
        return_pct=round(ret_pct, 2),
        annualized_return_pct=round(ann, 1),
        btc_start_price=round(btc_start, 2),
        btc_end_price=round(btc_end, 2),
        btc_return_pct=round(btc_ret, 2),
        trades=trades,
    ))


def _compute_gated_signal(
    timestamps_5m: np.ndarray,
    opens_5m: np.ndarray,
    highs_5m: np.ndarray,
    lows_5m: np.ndarray,
    closes_5m: np.ndarray,
    volumes_5m: np.ndarray,
    signal_name: str,
    rolling_window_days: int,
    check_frequency: str,
    threshold: float,
) -> np.ndarray:
    """Compute the gating signal mapped to 5m bars.

    1. Resample 5m to daily candles
    2. Compute indicators on daily data
    3. Compute raw signal (EMA spread or EMA200 distance)
    4. Apply rolling window average
    5. Apply check frequency (hold signal until next check)
    6. Map back to 5m bars

    Returns:
        Boolean array (len=n_5m): True = grid should be ON
    """
    n = len(timestamps_5m)
    ts_list = list(timestamps_5m)

    # Group 5m bars into days
    day_groups: dict[str, list[int]] = {}
    for i, ts in enumerate(ts_list):
        day_key = ts.strftime("%Y-%m-%d")
        if day_key not in day_groups:
            day_groups[day_key] = []
        day_groups[day_key].append(i)

    # Build daily OHLCV
    day_keys = list(day_groups.keys())
    n_days = len(day_keys)
    daily_opens = np.empty(n_days, dtype=np.float64)
    daily_highs = np.empty(n_days, dtype=np.float64)
    daily_lows = np.empty(n_days, dtype=np.float64)
    daily_closes = np.empty(n_days, dtype=np.float64)
    daily_volumes = np.empty(n_days, dtype=np.float64)

    for j, key in enumerate(day_keys):
        indices = day_groups[key]
        daily_opens[j] = opens_5m[indices[0]]
        daily_highs[j] = float(np.max(highs_5m[indices]))
        daily_lows[j] = float(np.min(lows_5m[indices]))
        daily_closes[j] = closes_5m[indices[-1]]
        daily_volumes[j] = float(np.sum(volumes_5m[indices]))

    # Compute indicators on daily data
    engine = IndicatorEngine()
    daily_ind = engine.compute_full(
        daily_opens, daily_highs, daily_lows, daily_closes, daily_volumes,
    )

    # Compute raw daily signal
    raw_signal = np.full(n_days, np.nan)

    if signal_name == "ema_spread":
        ema9 = daily_ind.ema_9
        ema21 = daily_ind.ema_21
        valid = ~np.isnan(ema9) & ~np.isnan(ema21) & (ema21 > 0)
        raw_signal[valid] = (ema9[valid] - ema21[valid]) / ema21[valid]
    elif signal_name == "ema200_dist":
        ema200 = daily_ind.ema_200
        valid = ~np.isnan(ema200) & (ema200 > 0)
        raw_signal[valid] = (daily_closes[valid] - ema200[valid]) / ema200[valid]
    else:
        raise ValueError(f"Unknown signal: {signal_name}")

    # Apply rolling window average
    smoothed = np.full(n_days, np.nan)
    w = rolling_window_days
    for j in range(w - 1, n_days):
        chunk = raw_signal[j - w + 1: j + 1]
        valid_chunk = chunk[~np.isnan(chunk)]
        if len(valid_chunk) >= w // 2:
            smoothed[j] = float(np.mean(valid_chunk))

    # Apply check frequency: only re-evaluate on check days
    # Between checks, hold the previous decision
    daily_decision = np.full(n_days, False)
    current_decision = False

    for j in range(n_days):
        should_check = False

        if check_frequency == "daily":
            should_check = True
        elif check_frequency == "weekly":
            # Check on Mondays (weekday 0)
            ts = ts_list[day_groups[day_keys[j]][0]]
            should_check = ts.weekday() == 0
        elif check_frequency == "monthly":
            # Check on 1st of month
            ts = ts_list[day_groups[day_keys[j]][0]]
            should_check = ts.day <= 1  # first trading day

        if should_check and not np.isnan(smoothed[j]):
            current_decision = smoothed[j] > threshold

        daily_decision[j] = current_decision

    # Map daily decision back to 5m bars
    signal_5m = np.full(n, False)
    for j, key in enumerate(day_keys):
        if daily_decision[j]:
            for idx in day_groups[key]:
                signal_5m[idx] = True

    return signal_5m


# ── Cycle indicator gate constants and computation ──

CYCLE_INDICATOR_NAMES = [
    "pi_cycle_ratio", "mayer_multiple", "two_year_ma_mult", "four_year_ma_mult",
    "rsi_22", "rainbow_band", "ann_ratio_3m", "golden_ratio_band",
    "mvrv_ratio", "mvrv_zscore", "nupl", "puell_multiple",
    "s2f_multiple", "exchange_netflow_pct", "thermocap_multiple", "exchange_supply_pct",
    "active_addr_mom", "addr_bal_growth", "hash_ribbon", "fee_multiple",
    "tx_momentum", "roi_1yr", "roi_30d", "vol_momentum", "nvm_ratio",
]


def _compute_cycle_gate_signal(
    timestamps_5m: np.ndarray,
    cycle_dates: list,
    cycle_matrix: np.ndarray,
    cycle_columns: list[str],
    indicator_name: str,
    percentile_threshold: float,
    direction: str = "below",
) -> np.ndarray:
    """Compute a cycle-indicator gate signal mapped to 5m bars.

    Algorithm (ported from analysis/new_gate_analysis.py make_cycle_gate):
    1. Extract indicator column from matrix
    2. Compute expanding percentile for each day (day 30+, min 20 valid values)
    3. Apply threshold: gate ON when percentile below (or above) threshold
    4. Map daily decisions to 5m bars via date-key lookup

    Args:
        timestamps_5m: Array of datetime objects for 5m bars
        cycle_dates: List of datetime objects for daily cycle data
        cycle_matrix: Shape (n_days, 25) array of indicator values
        cycle_columns: List of 25 column names
        indicator_name: Which indicator to use (e.g. "rainbow_band")
        percentile_threshold: Percentile cutoff (e.g. 40.0)
        direction: "below" = gate ON when percentile < threshold,
                   "above" = gate ON when percentile > threshold

    Returns:
        Boolean array (len=n_5m): True = grid should be ON
    """
    # 1. Extract indicator column
    if indicator_name not in cycle_columns:
        raise ValueError(
            f"Unknown cycle indicator: {indicator_name}. "
            f"Available: {', '.join(cycle_columns)}"
        )
    j = cycle_columns.index(indicator_name)
    col = cycle_matrix[:, j]
    n_days = len(col)

    # 2. Compute expanding percentile for each day
    pctiles = np.full(n_days, np.nan)
    for i in range(30, n_days):
        past = col[: i + 1]
        valid = past[~np.isnan(past)]
        if len(valid) >= 20:
            val = col[i]
            if not np.isnan(val):
                pctiles[i] = np.sum(valid <= val) / len(valid) * 100.0

    # 3. Build daily gate dict (date_key -> bool)
    daily_gate: dict[str, bool] = {}
    for i, d in enumerate(cycle_dates):
        k = d.strftime("%Y-%m-%d") if hasattr(d, "strftime") else str(d)[:10]
        if not np.isnan(pctiles[i]):
            if direction == "below":
                daily_gate[k] = bool(pctiles[i] < percentile_threshold)
            else:
                daily_gate[k] = bool(pctiles[i] > percentile_threshold)
        else:
            daily_gate[k] = False

    # 4. Map daily decisions to 5m bars
    n_5m = len(timestamps_5m)
    signal_5m = np.full(n_5m, False)
    for i in range(n_5m):
        ts = timestamps_5m[i]
        day_key = ts.strftime("%Y-%m-%d") if hasattr(ts, "strftime") else str(ts)[:10]
        if daily_gate.get(day_key, False):
            signal_5m[i] = True

    return signal_5m


def _run_ungated(
    symbol: str,
    timestamps_5m: np.ndarray,
    opens_5m: np.ndarray,
    highs_5m: np.ndarray,
    lows_5m: np.ndarray,
    closes_5m: np.ndarray,
    volumes_5m: np.ndarray,
    indicators_5m: IndicatorResult,
    grid_params: GridSweepParams,
    capital: float,
    warmup_bars: int = 0,
) -> BacktestMetrics:
    """Run a full ungated (always-on) grid backtest for comparison."""
    n = len(timestamps_5m)
    exchange = SimulatedExchange(capital)
    grid = GridStrategy(
        symbol=symbol,
        capital=capital,
        grid_range_pct=grid_params.grid_range_pct,
        num_levels=grid_params.num_levels,
        recalibrate_hours=grid_params.recalibrate_hours,
        recalibrate_shift_pct=grid_params.recalibrate_shift_pct,
        stop_loss_pct=grid_params.stop_loss_pct,
        min_range_pct=grid_params.min_range_pct,
        max_range_pct=grid_params.max_range_pct,
        atr_range_mult=grid_params.atr_range_mult,
    )
    grid.activate()

    equity_curve: list[float] = []
    trade_pnls: list[float] = []

    for i in range(warmup_bars, n):
        ts = timestamps_5m[i]
        if isinstance(ts, np.datetime64):
            ts = ts.astype("datetime64[ms]").astype(datetime)
        o = opens_5m[i]
        h = highs_5m[i]
        l = lows_5m[i]
        c = closes_5m[i]
        v = volumes_5m[i]

        fills = exchange.process_candle(symbol, ts, o, h, l, c)
        for fill in fills:
            reactive_orders = grid.on_fill(fill)
            for order in reactive_orders:
                exchange.place_order(order)
            if fill.pnl != 0:
                trade_pnls.append(fill.pnl)

        orders = grid.on_candle(i, ts, o, h, l, c, v, indicators_5m)
        if orders:
            exchange.cancel_strategy_orders("grid")
            for order in orders:
                exchange.place_order(order)

        equity = exchange.get_equity({symbol: c})
        equity_curve.append(equity)

    return compute_metrics(
        equity_curve,
        trade_pnls,
        exchange.total_fees,
        bars_per_year=105_120,
    )


@dataclass
class BuySellResult:
    """Result of a simple buy/sell signal strategy."""

    signal_name: str
    rolling_window_days: int
    check_frequency: str
    threshold: float

    final_equity: float
    total_return_pct: float
    max_drawdown_pct: float
    num_trades: int  # round trips (buy+sell = 1 trade)
    total_fees: float
    periods: list[GatedPeriod] = field(default_factory=list)
    equity_curve: list[float] = field(default_factory=list)


def run_buy_sell_backtest(
    timestamps_5m: np.ndarray,
    closes_5m: np.ndarray,
    signal_name: str = "ema_spread",
    rolling_window_days: int = 90,
    check_frequency: str = "daily",
    threshold: float = -0.000017,
    capital: float = 1200.0,
    warmup_bars: int = 0,
    fee_rate: float = 0.001,  # 0.1% per trade (taker)
    # Need full OHLCV for signal computation
    opens_5m: np.ndarray | None = None,
    highs_5m: np.ndarray | None = None,
    lows_5m: np.ndarray | None = None,
    volumes_5m: np.ndarray | None = None,
) -> BuySellResult:
    """Simple buy/sell strategy using the same gating signal.

    - Signal ON → buy BTC with full capital
    - Signal OFF → sell BTC, hold USDT
    - Fees applied on each buy and sell
    """
    n = len(timestamps_5m)

    # Compute the same gating signal
    gate_signal = _compute_gated_signal(
        timestamps_5m,
        opens_5m if opens_5m is not None else closes_5m,
        highs_5m if highs_5m is not None else closes_5m,
        lows_5m if lows_5m is not None else closes_5m,
        closes_5m,
        volumes_5m if volumes_5m is not None else np.ones(n),
        signal_name=signal_name,
        rolling_window_days=rolling_window_days,
        check_frequency=check_frequency,
        threshold=threshold,
    )

    # Simple state machine: USDT or BTC
    usdt = capital
    btc_amount = 0.0
    holding_btc = False
    equity_curve: list[float] = []
    total_fees = 0.0
    num_trades = 0

    # Period tracking
    periods: list[GatedPeriod] = []
    period_start_idx = warmup_bars
    period_start_equity = capital
    current_state = "OFF"
    initial_on = bool(gate_signal[warmup_bars]) if warmup_bars < n else False

    peak_equity = capital
    max_dd = 0.0

    for i in range(warmup_bars, n):
        c = float(closes_5m[i])
        should_be_on = bool(gate_signal[i])

        # First bar: buy if signal is ON
        if i == warmup_bars and should_be_on:
            fee = usdt * fee_rate
            total_fees += fee
            btc_amount = (usdt - fee) / c
            usdt = 0.0
            holding_btc = True
            current_state = "ON"

        elif should_be_on and not holding_btc:
            # Buy BTC
            if i > warmup_bars:
                eq = usdt
                _close_period(
                    periods, current_state, timestamps_5m, closes_5m,
                    period_start_idx, i, period_start_equity, eq, 0,
                )
                period_start_idx = i
                period_start_equity = eq
            fee = usdt * fee_rate
            total_fees += fee
            btc_amount = (usdt - fee) / c
            usdt = 0.0
            holding_btc = True
            current_state = "ON"
            num_trades += 1

        elif not should_be_on and holding_btc:
            # Sell BTC
            gross = btc_amount * c
            fee = gross * fee_rate
            total_fees += fee
            usdt = gross - fee
            btc_amount = 0.0
            holding_btc = False
            if i > warmup_bars:
                _close_period(
                    periods, current_state, timestamps_5m, closes_5m,
                    period_start_idx, i, period_start_equity, usdt, 1,
                )
                period_start_idx = i
                period_start_equity = usdt
            current_state = "OFF"
            num_trades += 1

        # Track equity
        equity = usdt + btc_amount * c if holding_btc else usdt
        equity_curve.append(equity)

        if equity > peak_equity:
            peak_equity = equity
        dd = (equity - peak_equity) / peak_equity * 100 if peak_equity > 0 else 0.0
        if dd < max_dd:
            max_dd = dd

    # Close final period
    if n > warmup_bars:
        final_eq = equity_curve[-1] if equity_curve else capital
        _close_period(
            periods, current_state, timestamps_5m, closes_5m,
            period_start_idx, n - 1, period_start_equity, final_eq,
            1 if holding_btc else 0,
        )

    final_equity = equity_curve[-1] if equity_curve else capital
    total_return = (final_equity - capital) / capital * 100

    return BuySellResult(
        signal_name=signal_name,
        rolling_window_days=rolling_window_days,
        check_frequency=check_frequency,
        threshold=threshold,
        final_equity=round(final_equity, 2),
        total_return_pct=round(total_return, 2),
        max_drawdown_pct=round(max_dd, 1),
        num_trades=num_trades,
        total_fees=round(total_fees, 2),
        periods=periods,
        equity_curve=equity_curve,
    )
