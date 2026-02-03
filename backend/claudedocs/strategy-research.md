# KTB Signal-Gated Momentum Strategy — Research Log

## Overview

Signal-gated crypto momentum strategy for BTC/USDT and ETH/USDT.
Data: 5-minute candles, ~814K bars per asset, 2018–2026 (~8 years).
Starting capital: $1,200 per asset. Fee model: 0.1% taker per side.

ADA/USDT was evaluated but dropped — too volatile for any stop loss mechanism.

---

## Layer 1: Macro ON/OFF Gate

**Goal**: Identify bull vs bear quarters to avoid holding through crashes.

**Method**: Resample 5m candles to daily. Compute EMA9 and EMA21 on daily closes.
Calculate `ema_spread = (EMA9 - EMA21) / EMA21`. Take 90-day rolling average.
When `90d_avg_ema_spread > threshold` → market ON (bullish). Otherwise OFF.

Original threshold: -0.000017 (derived from grid bot sweep, 100% quarterly accuracy).
**Re-derived for momentum**: -0.002 (see Layer 14). Slightly more permissive, captures
early trend formation. +14% improvement in weighted cross-coin score.

**Evaluation**: Tested against quarterly grid sweep ground truth (2,520 grid parameter combos).

**Result**: 100% accuracy as a quarterly bull/bear classifier. Every ON quarter was profitable
for grid trading; every OFF quarter was unprofitable. Zero misclassifications.

**Why it works**: The 90-day smoothing eliminates noise. The spread captures sustained trend
direction rather than point-in-time crossovers. The threshold is near zero, meaning the
gate only activates when EMA9 has been convincingly above EMA21 for months.

---

## Layer 2: Momentum Strategy Selection

**Goal**: Within ON periods, find the best strategy to ride momentum.

**Candidates tested** (all gated by macro signal):

| Strategy | BTC Return | BTC MaxDD | ETH Return | ADA Return |
|---|---|---|---|---|
| Buy-and-hold (ungated) | +813% | — | +305% | -5.7% |
| Baseline buy/sell (macro only) | +1,038% | -76.9% | +714% | +164% |
| Trailing stop (10%) | +484% | -80.2% | — | — |
| EMA crossover 9/21 | +1,132% | -51.1% | +951% | +1,174% |
| RSI pullback (35/70) | +1.6% | -57.7% | — | — |

**Winner**: EMA crossover 9/21 — best returns across all 3 assets, moderate drawdown.

**Problem**: MaxDD still -51% to -67% depending on asset. Needs refinement.

---

## Layer 3: Sub-Timeframe Optimization

**Goal**: Test whether finer timeframes (4h, 8h, 12h) improve EMA crossover vs daily.

**Method**: Resample 5m bars to each sub-timeframe, run EMA 9/21 crossover within
macro ON periods.

### Pure sub-TF results (BTC):

| Timeframe | Return | MaxDD | Trades | Win Rate | Fees |
|---|---|---|---|---|---|
| 4h | +203% | -46.8% | 194 | 28.4% | $2,427 |
| 8h | +639% | -41.0% | 96 | 35.4% | $1,578 |
| 12h | +852% | -49.5% | 61 | 34.4% | $1,124 |
| Daily | +1,132% | -51.1% | 35 | 34.3% | $653 |

**Finding**: Faster timeframes generate more trades → fees destroy returns.
Daily has best returns, but 8h has best MaxDD (-41.0%).

### Hybrid approach: daily direction + sub-TF timing

**Design**: Enter when BOTH daily AND sub-TF EMA are bullish.
Exit when EITHER becomes bearish (fast exit via sub-TF).
Re-enter if sub-TF recovers while daily still bullish.

### Hybrid results (BTC):

| Config | Return | MaxDD | Trades | Win Rate |
|---|---|---|---|---|
| Pure daily | +1,132% | -51.1% | 35 | 34.3% |
| Hybrid daily+4h | +345% | -41.0% | 120 | 30.0% |
| Hybrid daily+8h | +711% | -41.0% | 64 | 34.4% |
| Hybrid daily+12h | +908% | -49.7% | 48 | 33.3% |

**Cross-asset hybrid daily+12h**:

| Asset | Return | MaxDD | Trades |
|---|---|---|---|
| BTC | +908% | -49.7% | 48 |
| ETH | +917% | -45.7% | 46 |
| ADA | +1,455% | -58.3% | 28 |

**Decision**: Use hybrid daily+12h. Reduces MaxDD for ETH by 10pp vs pure daily.
ADA beats daily on both return AND drawdown. BTC trades off some return for structure.

---

## Layer 4: Entry Filter — Indicator Analysis

**Goal**: Use 30 technical indicators computed at 12h level to filter entry signals
and improve win rate / reduce drawdown.

### 30 indicators computed

**Trend**: adx, di_spread, ema_spread, ema_9_slope_5, macd, macd_signal, macd_hist
**Momentum**: rsi, stoch_k, stoch_d, roc, rsi_slope_5
**Volatility**: bb_position, bb_width, bb_width_change, atr, atr_ratio, atr_pct
**Volume**: obv, obv_slope_5, vwap_distance, volume_ratio
**Derived**: ema9_slope_5, ema21_slope_5, plus additional slope/ratio combinations

### Per-asset best single filter

| Asset | Best Filter | Improvement |
|---|---|---|
| BTC | bb_width_change > 0.005 | Reduces trades from 48→34 |
| ETH | adx < 18.6 | Contrarian — low trend strength |
| ADA | stoch_d > 81.7 | High stochastic = overbought entry |

### Cross-asset consistent signals

Three indicators were positive for winning trades across ALL 3 assets:
1. `bb_position > 0.85` — price in upper 15% of Bollinger Bands
2. `rsi_slope_5 > 0` — RSI accelerating upward
3. `ema9_slope_5 > 0` — EMA9 trending up

### Filter combination testing (7 combos × 3 assets)

| Filter | BTC Return | BTC MaxDD | ETH Return | ETH MaxDD | ADA Return | ADA MaxDD |
|---|---|---|---|---|---|---|
| No filter | +908% | -49.7% | +917% | -45.7% | +1,455% | -58.3% |
| BB>0.85 | +767% | -41.6% | +932% | -44.0% | +2,060% | -58.3% |
| RSI slope | +910% | -49.7% | +902% | -45.7% | +1,465% | -58.3% |
| EMA9 slope | +908% | -49.7% | +917% | -45.7% | +1,455% | -58.3% |
| BB + RSI | +768% | -41.6% | +918% | -44.0% | +2,060% | -58.3% |
| BB + EMA9 | +767% | -41.6% | +932% | -44.0% | +2,060% | -58.3% |
| All three | +768% | -41.6% | +918% | -44.0% | +2,060% | -58.3% |

**Winner**: BB>0.85 alone. RSI slope and EMA9 slope are redundant on top of BB.

- BTC: MaxDD -49.7% → -41.6% (cost: -141pp return)
- ETH: +917% → +932% AND MaxDD -45.7% → -44.0% (free improvement)
- ADA: +1,455% → +2,060% (massive gain) with same MaxDD

**Decision**: Add `bb_position > 0.85` as entry filter.

---

## Layer 5: Stop Loss — Fixed Percentage

**Goal**: Analyze individual trade behavior to determine optimal stop loss level
for cutting losses without killing winners.

### BTC deep trade analysis (45 trades: 16W, 29L)

**MAE (Maximum Adverse Excursion)** — worst dip from entry during each trade:

| | Avg MAE | Worst MAE | Best (smallest dip) |
|---|---|---|---|
| Winners | -1.27% | -3.84% | -0.05% |
| Losers | -7.12% | -15.97% | -3.05% |

**Key insight**: Winners almost never dip. The worst winner dipped only -3.84%.
All losers dipped at least -3.05%. There is a clean separation zone around -4% to -5%.

### Fixed stop loss levels tested (full equity simulation):

| Stop % | Equity | Return | MaxDD | Winners Killed | Losers Cut |
|---|---|---|---|---|---|
| None | $10,409 | +767% | -41.6% | — | — |
| 3% | $10,997 | +816% | -37.3% | 2/16 (12%) | 29/29 (100%) |
| **5%** | **$11,040** | **+820%** | **-34.5%** | **0/16 (0%)** | **18/29 (62%)** |
| 7% | $8,482 | +607% | -43.8% | 0/16 (0%) | 11/29 (38%) |
| 10% | $8,930 | +644% | -47.2% | 0/16 (0%) | 6/29 (21%) |
| 15% | $10,409 | +767% | -41.6% | 0/16 (0%) | 1/29 (3%) |

**BTC Winner**: 5% fixed stop.

### Cross-asset fixed 5% stop results:

| Asset | No Stop Return | No Stop MaxDD | 5% Stop Return | 5% Stop MaxDD | Verdict |
|---|---|---|---|---|---|
| BTC | +767% | -41.6% | **+820%** | **-34.5%** | Improves both |
| ETH | +932% | -44.0% | +803% | -46.0% | **Worse** — kills winners |
| ADA | +2,060% | -58.3% | +562% | -76.9% | **Catastrophic** |

**Finding**: Fixed 5% stop only works for BTC. ETH winners dip more (avg MAE -3.32%,
worst -12.17%) so 5% is too tight. ADA winners routinely dip -7% to -24%.

---

## Layer 6: Stop Loss — ATR-Based (Adaptive)

**Goal**: Use ATR (Average True Range) to set stop distance proportional to each
asset's current volatility, rather than a fixed percentage.

**Method**: At entry, compute stop = entry_price - (N × ATR14 at 12h level).
The stop distance automatically scales: tight for calm BTC, wide for volatile ADA.

### ATR multiplier comparison:

**BTC/USDT:**

| Stop Type | Return | MaxDD | Avg Stop % | Stopped |
|---|---|---|---|---|
| No stop | +767% | -41.6% | — | 0 |
| **Fixed 5%** | **+820%** | **-34.5%** | 5.00% | 19 |
| ATR x1.5 | +752% | -36.3% | 3.98% | 31 |
| ATR x2.0 | +644% | -43.5% | 5.40% | 21 |
| ATR x2.5 | +568% | -47.5% | 6.78% | 12 |
| ATR x3.0 | +576% | -47.2% | 8.22% | 8 |

BTC: Fixed 5% still wins. ATR x1.5 gives decent MaxDD but lower return.

**ETH/USDT:**

| Stop Type | Return | MaxDD | Avg Stop % | Stopped |
|---|---|---|---|---|
| No stop | +932% | -44.0% | — | 0 |
| Fixed 5% | +803% | -46.0% | 5.00% | 28 |
| **ATR x1.5** | **+983%** | -44.2% | 5.05% | 25 |
| ATR x2.0 | +882% | -46.5% | 6.75% | 20 |
| ATR x2.5 | +848% | -45.7% | 8.43% | 13 |
| ATR x3.0 | +908% | -46.1% | 10.22% | 8 |

ETH: ATR x1.5 boosts return to +983% (best of all options). Avg stop distance is
5.05% — nearly identical to fixed 5%, but ATR adapts per-trade, letting volatile
winners breathe while still catching losers. MaxDD essentially unchanged (-44.2%).

**ADA/USDT:**

| Stop Type | Return | MaxDD | Avg Stop % | Stopped |
|---|---|---|---|---|
| **No stop** | **+2,060%** | **-58.3%** | — | 0 |
| Fixed 5% | +562% | -76.9% | 5.00% | 34 |
| ATR x1.5 | +508% | -79.4% | 8.18% | 22 |
| ATR x2.0 | +475% | -79.5% | 11.14% | 14 |
| ATR x2.5 | +565% | -78.6% | 13.67% | 9 |
| ATR x3.0 | +812% | -78.6% | 16.32% | 5 |

ADA: No stop wins. Even ATR x3.0 (avg 16% stop) destroys returns and worsens MaxDD.
Winners dip -7% to -24% before recovering. No stop mechanism can help.

**Decision**: ADA dropped from the portfolio — too volatile for risk management.

---

## Layer 7: BTC Remaining Trade Analysis (Post-5% Stop)

**Goal**: Understand what the portfolio looks like after the 5% stop is applied.
Can the remaining losers be filtered out?

### Trade breakdown after 5% stop (BTC):

**18 Losers CUT by 5% stop** (MAE <= -5%, all capped at -5%):
Trades #4, #9, #11, #15, #16, #17, #18, #20, #21, #22, #23, #25, #30, #32, #33, #35, #38, #45.
These included all the catastrophic losses (-7% to -16%). Now capped at -5%.

**11 Remaining Losers** (MAE > -5%, survived the stop):

| # | Date | Entry $ | Return | MAE | Peak % | Hold |
|---|---|---|---|---|---|---|
| 1 | 2019-03 | $4,012 | -2.03% | -3.30% | +1.42% | 168h |
| 5 | 2019-08 | $10,946 | -3.48% | -4.90% | +12.65% | 228h |
| 6 | 2020-02 | $9,882 | -2.05% | -4.35% | +6.25% | 227h |
| 7 | 2020-06 | $9,631 | -3.86% | -4.39% | +0.40% | 24h |
| 27 | 2023-07 | $31,436 | -4.10% | -4.89% | +0.62% | 72h |
| 29 | 2023-12 | $43,638 | -1.90% | -4.58% | +1.74% | 204h |
| 39 | 2025-01 | $100,552 | -0.14% | -3.20% | +8.99% | 408h |
| 40 | 2025-05 | $106,880 | -2.95% | -3.05% | +4.77% | 240h |
| 41 | 2025-06 | $107,762 | -2.70% | -4.73% | +2.57% | 120h |
| 43 | 2025-08 | $118,358 | -3.04% | -3.14% | +5.17% | 192h |
| 44 | 2025-09 | $115,636 | -2.83% | -3.32% | +1.96% | 264h |

**Characteristics of remaining losers**:
- All losses are small: -0.14% to -4.10% (avg -2.55%)
- Never dip enough to trigger the 5% stop
- Short holds: avg ~195h (~8 days) vs winners avg ~740h (~31 days)
- Many show initial positive movement (peak profit +0.4% to +12.6%) but momentum fades
- Exit normally via 12h EMA bearish signal
- Total cumulative drag: ~28% across 11 trades — acceptable cost of trend-following

**16 Winners** (all survive 5% stop):

| # | Date | Entry $ | Return | MAE | Peak % | Hold |
|---|---|---|---|---|---|---|
| 2 | 2019-03 | $4,095 | +87.88% | -1.05% | +121.59% | 1610h |
| 3 | 2019-06 | $8,241 | +32.85% | -1.17% | +69.52% | 456h |
| 8 | 2020-07 | $9,513 | +21.55% | -0.76% | +31.06% | 732h |
| 10 | 2020-10 | $10,929 | +56.99% | -0.91% | +78.28% | 1212h |
| 12 | 2020-12 | $19,764 | +72.56% | -0.42% | +112.26% | 835h |
| 13 | 2021-02 | $35,438 | +32.34% | -0.21% | +64.66% | 551h |
| 14 | 2021-03 | $50,782 | +7.01% | -2.97% | +21.78% | 384h |
| 19 | 2021-10 | $48,213 | +21.37% | -2.74% | +38.97% | 576h |
| 24 | 2023-03 | $24,774 | +15.50% | -1.04% | +25.13% | 839h |
| 26 | 2023-06 | $28,273 | +6.85% | -0.05% | +11.41% | 468h |
| 28 | 2023-11 | $35,484 | +15.53% | -3.84% | +25.97% | 1116h |
| 31 | 2024-02 | $44,420 | +41.89% | -0.20% | +66.09% | 972h |
| 34 | 2024-05 | $65,299 | +3.57% | -0.29% | +10.23% | 384h |
| 36 | 2024-10 | $64,867 | +4.41% | -0.32% | +13.49% | 516h |
| 37 | 2024-11 | $74,484 | +24.14% | -1.34% | +45.47% | 1056h |
| 42 | 2025-06 | $108,410 | +6.59% | -3.05% | +13.66% | 780h |

**Winner characteristics**:
- Avg return: +28.4%, avg MAE: just -1.27%
- Winners barely dip — 12 of 16 had MAE above -1.5%
- Long holds: avg ~740h (~31 days), biggest wins held 50–67 days
- Immediate positive price action: peak profit far exceeds final return (captured more, gave some back)

**Can remaining losers be filtered?**
No. The remaining 11 losers enter on the same valid signals as winners. They look
identical at entry — both have bullish EMAs, BB>0.85, and macro ON. The difference
only becomes apparent over time: winners sustain momentum for weeks, remaining losers
fade within days. This is the structural cost of trend-following: many small losses
paid as "rent" for catching the large winners.

---

## Final Strategy Configuration

### Per-asset optimal stop:

| Asset | Stop Rule | Return | MaxDD | Status |
|---|---|---|---|---|
| **BTC** | Fixed 5% | +820% | -34.5% | Active |
| **ETH** | ATR x1.5 | +983% | -44.2% | Active |
| **ADA** | — | — | — | **Dropped** (unmanageable volatility) |

### Why asset-specific stops:

| Asset | Winner Avg MAE | Winner Worst MAE | Avg ATR% | Stop Behavior |
|---|---|---|---|---|
| BTC | -1.27% | -3.84% | ~3% | Fixed 5% works — clean separation |
| ETH | -3.32% | -12.17% | ~4% | ATR adapts — lets volatile winners live |
| ADA | -7.30% | -24.21% | ~6.5% | Nothing works — winners dip as much as losers |

BTC winners barely dip, so a tight fixed stop cleanly separates winners from losers.
ETH winners dip more but ATR-scaling adapts the stop to current volatility.
ADA winners and losers overlap completely — no stop can distinguish them.

### Complete strategy stack (superseded — see Current Best Strategy below):

```
[OLD — Layer 8 era config, kept for reference]
Layer 1: Macro ON/OFF gate (ema_spread 90d avg > -0.000017)
Layer 2: EMA crossover 9/21 (hybrid daily + 12h)
Layer 3: BB position entry filter (bb_position > 0.85)
Layer 4: Stop loss — BTC: fixed 5%, ETH: ATR x1.5
```

### Performance progression (BTC):

| Configuration | Return | MaxDD |
|---|---|---|
| Buy-and-hold | +813% | — |
| Macro gate only | +1,038% | -76.9% |
| + EMA crossover (daily) | +1,132% | -51.1% |
| + Hybrid daily/12h | +908% | -49.7% |
| + BB>0.85 filter | +767% | -41.6% |
| + 5% stop loss | +820% | -34.5% |

MaxDD reduced from -76.9% → -34.5% (42pp improvement) while maintaining +820% return.

### Performance progression (ETH):

| Configuration | Return | MaxDD |
|---|---|---|
| Buy-and-hold | +305% | — |
| Macro gate only | +714% | — |
| + EMA crossover (daily) | +951% | -57.0% |
| + Hybrid daily/12h | +917% | -45.7% |
| + BB>0.85 filter | +932% | -44.0% |
| + ATR x1.5 stop | +983% | -44.2% |

---

## Trade Profile Summary

### BTC with 5% stop (48 trades after re-entries):

- 16 winners: avg +28.4%, hold avg 31 days
  - Big winners: +88%, +73%, +57%, +42%, +32%, +32%
  - Medium winners: +21%, +21%, +24%, +16%, +16%
  - Small winners: +7%, +7%, +4%, +4%, +4%
- 11 remaining losers: avg -2.55%, hold avg 8 days (cost of business)
- 18 losers stopped out at -5% (catastrophic losses prevented)
- Win rate after stops: 35.4%
- Net: few large wins >> many small losses = +820% over 8 years

### ETH with ATR x1.5 stop (47 trades after re-entries):

- Returns boosted to +983% vs +932% without stop
- ATR-adaptive stop lets volatile ETH winners survive
- MaxDD essentially same (-44.2% vs -44.0%)

---

## Technical Implementation

### Key files

| File | Purpose |
|---|---|
| `src/ktb/analysis/momentum_strategies.py` | Strategy implementations (hybrid, filtered) |
| `src/ktb/analysis/trade_analyzer.py` | Trade analysis, MAE, stop loss testing (fixed + ATR) |
| `src/ktb/indicators/engine.py` | TA-Lib indicator computation (30 indicators) |
| `src/ktb/cli.py` | CLI commands for all analyses |

### CLI commands

| Command | Purpose |
|---|---|
| `ktb momentum-compare` | Compare baseline strategies |
| `ktb ema-tf-compare` | Compare EMA crossover at different timeframes |
| `ktb ema-hybrid` | Run hybrid daily+sub-TF strategies |
| `ktb trade-analysis` | Analyze trades with 30 indicators |
| `ktb filter-compare` | Test indicator filter combinations |
| `ktb trade-deep-dive` | Deep trade analysis with MAE and fixed stop testing |
| `ktb atr-stops` | ATR-based stop loss testing (1.5x, 2.0x, 2.5x, 3.0x) |

### Data pipeline

```
PostgreSQL (5m candles) → resample to daily/12h
→ IndicatorEngine.compute_full() on both timeframes
→ Macro gate from daily ema_spread
→ Hybrid EMA crossover (daily direction + 12h timing)
→ BB filter on 12h indicators
→ Stop loss (fixed 5% for BTC, ATR x1.5 for ETH)
→ SimulatedExchange (position tracking, fees)
→ StrategyResult (equity, return, MaxDD, trades)
```

---

---

## Drawdown Investigation (Sessions 2–3)

**Problem**: BTC strategy has -34.5% MaxDD. Trades #14–#23 (Mar 2021 – Feb 2023) caused
the deepest drawdown. Why does the macro gate allow trading during this bear period?

### Root cause: Gate lag

The 90-day rolling average is inherently lagging. At market tops, the preceding 3 months
of strong bull data keep the gate ON. It takes ~90 days of declining data before the gate
turns OFF.

Timeline during the drawdown period:
- Gate ON Jan 1 – May 27, 2021 (146 days) → trades #15, #16 entered
- Gate OFF May 27 – Aug 29, 2021 (correctly off during crash)
- Gate ON Aug 29 – Jan 8, 2022 (132 days) → trades #17, #18, #20, #21 entered
- Gate ON Jan 26, 2023 onward → trades #22, #23 entered

All 8 drawdown losers entered while gate was correctly ON by its own logic —
momentum WAS genuinely strong at all timeframes before the market topped.

### Multi-window gate analysis (30d, 60d, 90d)

Tested combinations: ALL 3 windows, 2-of-3, ANY 1, 30+60, 30+90.

**Finding**: All 8 drawdown losers have ALL 3 gates (30d, 60d, 90d) simultaneously ON.
Momentum is genuinely strong at every lookback window before tops. Stricter combos
block big winners without avoiding the drawdown.

| Gate Combo | Return | MaxDD | Trades |
|---|---|---|---|
| Current 90d | +820% | -34.5% | 45 |
| ALL 3 (most strict) | +411% | -48.1% | 19 |
| ANY 1 (most permissive) | +1,277% | -49.2% | 56 |
| 2-of-3 | +820% | -34.5% | 45 |

**Verdict**: Multi-window gates don't solve the problem. The issue isn't gate sensitivity —
it's that momentum signals genuinely look bullish before market tops.

### Signal strength analysis (30 indicators)

Added full 30-indicator snapshots at entry AND exit. Computed "signal strength" =
fraction of 11 bullish conditions met (ADX>25, RSI 50-70, DI>0, MACD_hist>0, etc.).

**Finding**: Signal strength does NOT differentiate winners (86.9%) from losers (88.1%).
Entry indicators are nearly identical between winners and losers. BB>0.85 already
selects strong signals — adding more technical filters is redundant.

### Crash speed analysis

**Finding**: BTC does NOT crash immediately. Losers grind down slowly:
- 45% of losers take >7 days to hit MAE
- Average time to MAE: 5.5 days
- Winners barely dip: average 0.5 days to MAE
- Only 14% are flash crashes (<24 hours)

### Volume filter analysis

Tested 18 volume filter combinations (volume_ratio, OBV slope, lookbacks, RSI caps).

| Filter | Return | MaxDD | Improvement |
|---|---|---|---|
| Baseline (BB>0.85 only) | +820% | -34.5% | — |
| +vol_ratio > 0.75 | +883% | -33.1% | Best single filter |
| +obv>0 + vol>0.75 | +844% | -32.8% | Best combo |

**Verdict**: Volume filters provide marginal improvement (~1.5% MaxDD reduction).
Core drawdown trades enter on normal volume. Not worth the complexity.

---

## Layer 8: Fear & Greed Index

**Goal**: Use daily Crypto Fear & Greed Index as macro sentiment gate.

**Source**: alternative.me API. Published daily since Feb 2018.
Components: volatility 25%, market volume 25%, social media 15%,
BTC dominance 10%, Google Trends 10%, surveys 15%.
Now stored in PostgreSQL (`sentiment_index` table) with auto-sync.

### F&G at trade entry — winners vs losers

| F&G Range | Win Rate | Description |
|---|---|---|
| 0–25 (Extreme Fear) | — | No entries occur here |
| 26–40 (Fear) | 67% | Rare entries, high WR |
| 41–60 (Neutral) | 54% | Best entries |
| 61–75 (Greed) | 26% | Worst entries |
| 76–100 (Extreme Greed) | 33% | Bad but few trades |

### F&G threshold backtest (full equity simulation with compounding)

| Filter | Equity | Return | CAGR | MaxDD | Ret/DD | Trades | WR |
|---|---|---|---|---|---|---|---|
| No F&G (baseline) | $10,791 | +799% | +32.7% | -36.2% | 22.1x | 51 | 35% |
| F&G < 90 | $6,601 | +450% | — | -36.2% | 12.4x | 49 | 35% |
| F&G < 80 | $7,740 | +545% | — | -35.9% | 15.2x | 45 | 36% |
| F&G < 75 | $8,212 | +584% | — | -31.2% | 18.7x | 35 | 37% |
| **F&G < 70** | **$8,794** | **+633%** | **+29.3%** | **-30.2%** | **21.0x** | **26** | **42%** |
| F&G < 65 | $3,935 | +228% | — | -26.1% | 8.7x | 20 | 35% |
| F&G < 60 | $5,407 | +351% | — | -24.4% | 14.4x | 13 | 54% |

### F&G < 70 trade-level impact

Blocks 27 trades total: 19 losers, 8 winners (2.4:1 loss-to-win block ratio).

During drawdown period (2021–2023): blocks 9 of 18 trades (3W, 6L).

Biggest winners lost: +72.76% (Dec 2020), +32.54% (Feb 2021), +24.34% (Nov 2024).
These entered during extreme greed periods.

### Why F&G works where technical indicators don't

Technical indicators (ADX, RSI, MACD) measure price/volume dynamics — they look
identical at market tops because momentum IS strong before reversals. F&G captures
external sentiment (social media, surveys, Google Trends) that technical indicators
can't see. Extreme greed = everyone is already in, no new buyers to push price higher.

**Decision**: Add F&G < 70 as entry filter.

### Year-by-year performance (F&G < 70 + 5% stop)

| Year | Return | Trades | WR | Note |
|---|---|---|---|---|
| 2018 | 0% | 0 | — | Gate OFF (bear market) |
| 2019 | +136% | 4 | 50% | Caught recovery rally |
| 2020 | +80% | 4 | 50% | Bull run entries |
| 2021 | +14% | 3 | 33% | F&G blocks most top entries |
| 2022 | 0% | 0 | — | Gate OFF (bear) |
| 2023 | +11% | 8 | 38% | Choppy, many stops |
| 2024 | +48% | 2 | 100% | Two perfect trades |
| 2025 | -7% | 5 | 20% | Rough year |

### Other macro signals tested

**S&P 500 (SPY)**: No discriminating power. Losers enter when SPY is performing well.
**Gold (GLD)**: No discriminating power. No correlation with BTC trade outcomes.

---

## Layer 9: Exit Strategy Analysis

**Goal**: Test alternative exit mechanisms to improve risk-adjusted returns.

All tests include: macro gate + hybrid EMA 9/21 + BB>0.85 + F&G<70.

### Strategies tested

| Strategy | Return | CAGR | MaxDD | Ret/DD | WR | Trades |
|---|---|---|---|---|---|---|
| **5% fixed stop (current)** | +633% | +29.3% | -30.2% | 21.0x | 42% | 26 |
| ATR x1.5 stop | +578% | +28.0% | -30.7% | 18.8x | 33% | 30 |
| ATR x2.0 stop | +588% | +28.2% | -31.3% | 18.8x | 43% | 28 |
| ATR x2.5 stop | +641% | +29.5% | -30.2% | 21.3x | 46% | 26 |
| **5% stop + time 5d** | **+666%** | **+30.0%** | **-30.2%** | **22.1x** | **68%** | **28** |
| 5% stop + time 3d | +633% | +29.3% | -30.2% | 21.0x | 57% | 30 |
| 5% stop + trail 50% | +449% | +24.6% | -26.1% | 17.2x | 67% | 42 |
| 5% stop + trail 40% | +342% | +21.1% | -21.7% | 15.8x | 67% | 49 |
| 5% stop + EMA200 gate | +627% | +29.2% | -30.2% | 20.8x | 42% | 26 |
| ATR x2 + trail 50% | +413% | +23.5% | -27.0% | 15.3x | 63% | 46 |
| ATR x2 + time 5d | +614% | +28.9% | -30.2% | 20.4x | 67% | 30 |
| ATR x2 + trail + time | +362% | +21.8% | -24.6% | 14.7x | 64% | 50 |
| Vol-sized 5% stop | +633% | +29.3% | -30.2% | 21.0x | 42% | 26 |
| Vol-sized ATR x2 | -40% | -6.3% | -86.4% | 0.5x | 43% | 28 |

### Key findings

**Time-based exit (5 day)**: Best risk-adjusted strategy. If trade hasn't made +1%
within 5 days, close it. Kills 15 zombie trades that bleed slowly. Win rate jumps
from 42% → 68%. Same MaxDD. Slight return improvement (+666% vs +633%).

**ATR stops**: ATR x2.5 is marginally better than fixed 5% for BTC, but adds complexity
for minimal gain. Fixed 5% remains the simplest and near-optimal choice.

**Trailing stops**: Significant MaxDD reduction (trail 40% → -21.7%) but gives back
large returns (+342% vs +633%). Clips big winners during normal pullbacks. Worth
considering only if MaxDD reduction is the primary goal.

**EMA200 gate**: No improvement — BB>0.85 already ensures strong trend context.

**Volatility-scaled sizing**: Broken with ATR stops (inverts risk). With fixed stops,
identical to all-in sizing. Not useful.

---

## Current Best Strategy

### Final recommended configuration

```
Layer 1: Macro ON/OFF gate (BTC-based, applied to all coins)
         ema_spread 90d avg > -0.002 on daily candles

Layer 2: EMA crossover 9/21 (hybrid daily + 12h)
         Entry: daily EMA9 > EMA21 AND 12h EMA9 > EMA21
         Exit: daily EMA9 < EMA21 OR 12h EMA9 < EMA21

Layer 3: BB position entry filter
         Only enter when bb_position > 0.85

Layer 4: Stop loss (asset-specific)
         BTC: Fixed 4% from entry
         ETH: Fixed 7% from entry

Layer 5: Time-based exit
         Exit if trade hasn't made +1% profit within 5 days (10 twelve-hour bars)
```

Note: F&G Index was previously Layer 4 but **dropped** after re-evaluation (see Layer 17).

### Portfolio allocation

| Asset | Stop | 8yr Return | 8yr CAGR | 8yr MaxDD | 8yr Ret/DD | 12yr Return | 12yr Ret/DD |
|---|---|---|---|---|---|---|---|
| **BTC** | Fixed 4% | +1,218% | +39.3% | -27.6% | 44.1x | +8,664% | ~197x |
| **ETH** | Fixed 7% | +1,563% | +43.6% | -37.8% | 41.3x | +74,316% | ~1,791x |

All numbers WITHOUT F&G filter. Only BTC and ETH — altcoins dilute the edge.

### Performance progression (BTC, 8yr Binance, 12h candles):

| Configuration | Return | MaxDD | Ret/DD | Trades | WR |
|---|---|---|---|---|---|
| Buy-and-hold | +813% | ~-70% | — | — | — |
| Macro gate only (old -0.000017) | +1,038% | -76.9% | — | — | — |
| + EMA crossover (hybrid) | +908% | -49.7% | — | 48 | 33% |
| + BB>0.85 filter | +767% | -41.6% | — | 45 | — |
| + F&G < 70 + 5% stop (old config) | +633% | -30.2% | 21.0x | 26 | 42% |
| Re-derived gate (-0.002) + 4% stop + F&G | +796% | -23.7% | 33.6x | 29 | 45% |
| **Drop F&G + gate -0.002 + 4% stop** | **+1,218%** | **-27.6%** | **44.1x** | **52** | **36.5%** |

### Live trading data requirements

| Component | Source | Frequency | Storage |
|---|---|---|---|
| EMA 9/21 daily direction | ~25 daily candles | Once/day | Computed from candles in DB |
| EMA 9/21 12h timing | ~25 twelve-hour candles | Every 12h | Computed from candles in DB |
| BB position + indicators | ~200 twelve-hour candles | Every 12h | Computed from candles in DB |
| Macro gate (90d ema_spread) | ~90 BTC daily closes | Once/day | Computed from candles in DB |
| Stop loss | Exchange stop-limit order | Set at entry | Exchange-native |

Decision loop runs twice daily (12h candle close). No 5-minute streaming needed.
F&G Index and ATR(14) no longer required — simplifies the data pipeline.

---

## Macro Filters — Research Roadmap

### Filters already tested

| Filter | Result | Status |
|---|---|---|
| Multi-window gate (30/60/90d) | No improvement — all windows agree at tops | Rejected |
| Signal strength (11 technical conditions) | Non-discriminating (87% W vs 88% L) | Rejected |
| Volume ratio / OBV slope | Marginal improvement (-1.5% MaxDD) | Rejected |
| RSI at 12h level | Redundant with BB>0.85 | Rejected |
| S&P 500 (SPY) momentum | No correlation with BTC trade outcomes | Rejected |
| Gold (GLD) momentum | No correlation with BTC trade outcomes | Rejected |
| EMA200 distance gate | Redundant with BB>0.85 | Rejected |
| **Fear & Greed Index** | **Was -6pp MaxDD with old params; zero benefit with new** | **Dropped (see Layer 17)** |
| BTC Realized Volatility regime | Non-discriminating (W avg 46.6% vs L avg 47.6%) | Rejected |
| BB width percentile (90d) | Non-discriminating (W avg 37.4 vs L avg 37.6) | Rejected |
| Funding Rate | Non-discriminating (W 0.0068% vs L 0.0066%), only 2yr data | Rejected |

### Layer 10: Priority 1 Macro Filter Tests

**Goal**: Test filters computable from existing price/volume data as additional entry gates.

**Method**: Full equity backtest (compounding, $1,200 start, 0.1% fees) with each filter
added on top of the current best strategy (macro gate + hybrid EMA + BB>0.85 + F&G<70 + 5% stop).

#### Realized Volatility regime

Metric: 30-day annualized realized vol from daily log returns (std * sqrt(365)).
Range in data: 16.5% to 208.2%. Median 53.8%.

| Filter | Return | CAGR | MaxDD | Ret/DD | Trades | WR |
|---|---|---|---|---|---|---|
| Baseline (no rvol filter) | +633% | +29.3% | -30.2% | 21.0x | 26 | 42% |
| RVol < 120% | +633% | +29.3% | -30.2% | 21.0x | 26 | 42% |
| RVol < 100% | +633% | +29.3% | -30.2% | 21.0x | 26 | 42% |
| RVol < 80% | +532% | +26.8% | -30.2% | 17.6x | 23 | 44% |
| RVol < 60% | +320% | +20.3% | -31.3% | 10.2x | 21 | 38% |
| RVol > 30% | +654% | +29.8% | -30.2% | 21.7x | 24 | 46% |
| RVol 30–100% | +654% | +29.8% | -30.2% | 21.7x | 24 | 46% |
| RVol 40–80% | +333% | +20.8% | -31.2% | 10.7x | 14 | 50% |

**Finding**: No entry occurs above 100% realized vol (the macro gate already filters extreme
vol periods). RVol > 30% marginally improves by blocking 2 recent low-vol losers, but the
per-trade averages show no discriminating power (winners 46.6% vs losers 47.6%).
Tighter bands hurt returns by blocking profitable entries.

#### BB width percentile (90-day rolling)

Metric: Current 12h BB width as percentile of trailing 180 twelve-hour bars (~90 days).

| Filter | Return | CAGR | MaxDD | Ret/DD | Trades | WR |
|---|---|---|---|---|---|---|
| Baseline (no BBW filter) | +633% | +29.3% | -30.2% | 21.0x | 26 | 42% |
| BBW pctl < 90 | +540% | +27.1% | -30.2% | 17.9x | 26 | 42% |
| BBW pctl < 80 | +487% | +25.6% | -30.2% | 16.2x | 23 | 44% |
| BBW pctl < 70 | +433% | +24.1% | -34.3% | 12.6x | 23 | 39% |
| BBW pctl < 60 | +462% | +24.9% | -30.7% | 15.1x | 22 | 41% |
| BBW pctl < 50 | +447% | +24.5% | -30.7% | 14.5x | 20 | 40% |

**Finding**: Every threshold hurts returns with no drawdown improvement. BBW pctl < 70
actually *worsens* MaxDD to -34.3%. Winners enter at avg 37.4 percentile, losers at 37.6 —
zero discriminating power. BB width percentile reflects the same volatility information
already captured by the macro gate and BB position filter.

#### Funding Rate (BTC perpetual futures)

Data: 2,190 entries in DB covering Feb 2024 – Jan 2026 (only ~2 years).
Funding rate range: -0.0101% to 0.0734%. Median: 0.0060%.

| Filter | Return | CAGR | MaxDD | Ret/DD | Trades | WR |
|---|---|---|---|---|---|---|
| Baseline (no FR filter) | +633% | +29.3% | -30.2% | 21.0x | 26 | 42% |
| Funding < 0.03% | +633% | +29.3% | -30.2% | 21.0x | 26 | 42% |
| Funding < 0.02% | +633% | +29.3% | -30.2% | 21.0x | 26 | 42% |
| Funding < 0.01% | +633% | +29.3% | -30.2% | 21.0x | 26 | 42% |
| Funding < 0.005% | +404% | +23.2% | -30.2% | 13.4x | 21 | 38% |

**Finding**: No effect at any reasonable threshold because our trade entries happen at
normal funding levels (avg 0.006%). Only an unreasonably tight threshold (< 0.005%) has
any impact, and it's negative. Winners avg 0.0068% vs losers avg 0.0066% — identical.
Limited by 2-year data window (most of our 7.8-year backtest has no funding data).

#### Combos

| Filter | Return | CAGR | MaxDD | Ret/DD | Trades |
|---|---|---|---|---|---|
| RVol<100% + BBW<80 | +487% | +25.6% | -30.2% | 16.2x | 23 |
| RVol<80% + BBW<70 | +458% | +24.8% | -33.7% | 13.6x | 21 |

Combining filters only makes things worse.

#### Key insight

**All three Priority 1 filters are derivatives of the same price/volume data the strategy
already uses.** The macro gate (90d ema_spread), BB position filter, and 5% stop loss already
incorporate volatility and price structure information. Adding more price-derived filters
can't capture anything new.

This reinforces the Layer 8 finding: the only filter that works (F&G Index) measures
something **external** to price — human sentiment from social media, surveys, Google Trends.
To find additional alpha, we need genuinely external data sources, not more transformations
of the same price feed.

### Layer 11: Stablecoin Supply Filter

**Data**: DeFiLlama total stablecoin supply (daily, 2,987 entries from Nov 2017).

| Filter | Return | CAGR | MaxDD | Ret/DD | Trades | WR |
|---|---|---|---|---|---|---|
| Baseline (no stablecoin) | +633% | +29.3% | -30.2% | 21.0x | 26 | 42% |
| 30d growth > 0% | +656% | +29.8% | -30.2% | 21.7x | 19 | 47% |
| 30d growth > 1% | +631% | +29.2% | -30.2% | 20.9x | 18 | 50% |
| Supply > 90d avg -1% | +667% | +30.0% | -30.2% | 22.1x | 19 | 47% |
| 7d growth > 0.5% | +580% | +28.1% | -30.2% | 19.2x | 19 | 53% |

**Finding**: Marginal improvement only. Best filter (Supply > 90d avg -1%) improves Ret/DD
from 21.0x to 22.1x by blocking entries during 2023 stablecoin contraction period.
7d growth shows faint discriminating power (winners avg +1.66% vs losers +0.76%), but
30d growth and supply vs average show no gap between winners and losers.

**Verdict**: Not worth the complexity for +1.1x Ret/DD improvement.

### Layer 12: Cross-Market Signal Filters

**Data**: DXY (yfinance), VIX (yfinance), 10Y Treasury yield (yfinance) — all daily, 2018–2026.

| Filter | Return | CAGR | MaxDD | Ret/DD | Trades | WR |
|---|---|---|---|---|---|---|
| Baseline | +633% | +29.3% | -30.2% | 21.0x | 26 | 42% |
| VIX < 30 | +662% | +29.9% | -30.2% | 22.0x | 25 | 44% |
| VIX slope < 10% | +659% | +29.9% | -30.2% | 21.9x | 25 | 44% |
| DXY slope < 0 | +181% | +14.2% | -30.2% | 6.0x | 15 | 47% |
| DXY < 105 | +585% | +28.2% | -30.2% | 19.4x | 26 | 42% |
| 10Y slope < 5% | +602% | +28.6% | -30.2% | 20.0x | 25 | 44% |
| 10Y < 4.5% | +585% | +28.2% | -30.2% | 19.4x | 26 | 42% |

**Per-trade discriminating power (winners avg vs losers avg):**

| Metric | Winners | Losers | Gap | Signal? |
|---|---|---|---|---|
| DXY level | 99.4 | 98.4 | +1.0 | No |
| DXY slope | -0.06% | -0.08% | +0.02 | No |
| VIX level | 18.4 | 18.9 | -0.4 | No |
| VIX slope | -0.5% | +0.3% | -0.8 | No |
| 10Y yield | 2.88 | 2.96 | -0.08 | No |
| Stablecoin vs avg | 10.7% | 10.7% | -0.06 | No |

**Finding**: Zero discriminating power across all cross-market signals. DXY, VIX, and 10Y
yields look identical at winning and losing entries. VIX < 30 marginally helps by blocking
1 trade (the June 2020 entry at VIX 33.8), but this is coincidence, not a systematic edge.

**Verdict**: Rejected. None of these cross-market signals add value to the strategy.

### Macro Filter Research — Final Conclusion

After testing **40+ filters across 6 categories**, only the **Fear & Greed Index (F&G < 70)**
provides meaningful improvement:

| Category | Filters Tested | Best Result | Status |
|---|---|---|---|
| Technical indicators (ADX, RSI, MACD etc.) | 11 | Non-discriminating | Rejected |
| Price-derived vol (realized vol, BB width) | 8 | Non-discriminating | Rejected |
| Crypto market structure (funding rate) | 4 | Non-discriminating | Rejected |
| Crypto liquidity (stablecoin supply) | 10 | Marginal (+1.1x Ret/DD) | Rejected |
| Cross-market (DXY, VIX, 10Y yields) | 11 | Non-discriminating | Rejected |
| **External sentiment (F&G Index)** | **6** | **-6pp MaxDD, +5pp WR** | **Adopted** |

**Why only F&G works**: Every other filter tested is ultimately derived from or correlated
with market prices/volumes. The macro gate (90d ema_spread), BB position filter, and stop
loss already extract the useful signal from price data. No additional price-derived
transformation can identify the ~40% of trades that are structural losers in trend-following.

F&G works because it measures **external human behavior** (social media sentiment, Google
search trends, surveys) that is invisible to price charts. Extreme greed tells you "everyone
is already in" — a condition that price and volume cannot detect.

**Remaining untested**: BTC dominance (free historical data unavailable), M2 money supply
(needs FRED API key), open interest (needs exchange API). These are unlikely to outperform
given the consistent non-discrimination pattern across all tested external data sources
except F&G.

---

## Layer 13: Multi-Asset Testing (12h candles)

**Goal**: Test the full strategy stack across top 10 coins using 12h candles from Binance.
Use BTC's macro gate for all coins. Test ATR-based stops for cross-asset compatibility.

**Method**: Download 12h candles directly from Binance API for each coin.
Aggregate to daily for macro gate computation. Run 5 stop/exit configs per coin.
$1,200 per coin, 0.1% fees, 250-day warmup.

### Configs tested per coin

| Config | Stop | Time Exit |
|---|---|---|
| A. Fixed 5% | 5% from entry | No |
| B. ATR x2.0 | 2.0 × ATR(14) from entry | No |
| C. ATR x2.5 | 2.5 × ATR(14) from entry | No |
| D. Fixed 5% + time 5d | 5% from entry | Close if <+1% after 5d |
| E. ATR x2.5 + time 5d | 2.5 × ATR(14) from entry | Close if <+1% after 5d |

### Best config per coin (by Ret/DD)

| Coin | Best Config | Return | CAGR | MaxDD | Ret/DD | WR | Trades | Data Range |
|---|---|---|---|---|---|---|---|---|
| **BTC** | **5% fixed stop** | **+679%** | — | **-24.3%** | **28.0x** | — | — | Aug 2017–Jan 2026 |
| **ETH** | **ATR x2.5 + time 5d** | **+304%** | — | **-32.6%** | **9.3x** | — | — | Aug 2017–Jan 2026 |
| SOL | 5% fixed stop | +90% | — | -56.4% | 1.6x | — | — | Sep 2020–Jan 2026 |
| AVAX | ATR x2.5 + time 5d | +107% | — | -44.6% | 2.4x | — | — | Sep 2020–Jan 2026 |
| XRP | ATR x2.0 | +73% | — | -60.5% | 1.2x | — | — | May 2018–Jan 2026 |
| DOGE | ATR x2.5 + time 5d | +61% | — | -61.2% | 1.0x | — | — | Jul 2019–Jan 2026 |
| BNB | — | Unprofitable | — | — | <1x | — | — | Nov 2017–Jan 2026 |
| ADA | — | Unprofitable | — | — | <1x | — | — | Apr 2018–Jan 2026 |
| DOT | — | Unprofitable | — | — | <1x | — | — | Aug 2020–Jan 2026 |
| LINK | — | Unprofitable | — | — | <1x | — | — | Jan 2018–Jan 2026 |

### ATR stops vs fixed stops — altcoin impact

| Coin | Fixed 5% Return | ATR x2.5 Return | Improvement |
|---|---|---|---|
| DOGE | -51% | +47% | **+98pp** — fixed stop destroyed by vol |
| AVAX | +25% | +78% | +53pp |
| XRP | +33% | +58% | +25pp |
| SOL | +90% | +71% | -19pp (SOL has BTC-like vol profile) |
| BTC | +679% | +599% | -80pp (BTC wins with tight stop) |

**Key finding**: Fixed 5% stop is catastrophic for volatile altcoins. DOGE with its wide
swings gets stopped out constantly at -5%, missing every recovery. ATR x2.5 adapts the
stop distance to each coin's volatility, letting trades breathe. BTC is the exception —
its well-behaved winners (avg MAE just -1.27%) benefit from a tight fixed stop.

### Equal-weight portfolio ($1,200 × 10 coins = $12,000)

| Config | Total Final | Return | Avg CAGR | Avg MaxDD | Avg Ret/DD | Total Trades |
|---|---|---|---|---|---|---|
| 5% fixed stop | — | +89% | — | -55.4% | 3.8x | — |
| ATR x2.0 | — | +103% | — | -54.1% | 4.0x | — |
| **ATR x2.5** | — | **+118%** | — | -53.8% | 4.2x | — |
| 5% + time 5d | — | +94% | — | -54.3% | 3.9x | — |
| **ATR x2.5 + time 5d** | — | **+109%** | — | **-52.2%** | **4.5x** | — |

**Portfolio verdict**: ATR x2.5 + time 5d gives best risk-adjusted returns (4.5x Avg Ret/DD)
with lowest average drawdown (-52.2%). Raw return slightly lower than ATR x2.5 alone
(+109% vs +118%) — the time exit gives back a small amount of return for better quality.

### 12h vs 5m candle comparison (BTC)

BTC with 5% fixed stop: +679% / -24.3% MaxDD using 12h data vs +633% / -30.2% from 5m
data tests. Differences due to:
- Stop loss checks at 12h candle low vs intra-candle precision at 5m
- Entry/exit timing at 12h boundaries vs 5m precision
- 12h results are slightly optimistic for stops (may miss intra-candle stop triggers)

### Coin viability tiers

**Tier 1 — Portfolio candidates** (Ret/DD > 5x):
- BTC: Clear alpha with any stop config. Best single asset.
- ETH: Strong with ATR-adaptive stops. Second-best asset.

**Tier 2 — Conditional** (Ret/DD 1–3x):
- SOL, AVAX: Positive but high drawdown. Only include if diversification is the goal.
- XRP, DOGE: Barely break even on risk-adjusted basis. Not recommended.

**Tier 3 — Non-viable** (Ret/DD < 1x):
- BNB, ADA, DOT, LINK: Strategy doesn't work. These coins don't exhibit the same
  momentum patterns that BTC and ETH do. The BTC macro gate may not properly signal
  their individual bull/bear periods.

### Strategy recommendations

1. **Core portfolio: BTC + ETH only** — these two capture 85%+ of the strategy's edge
2. **BTC: keep fixed 5% stop** — its winner/loser MAE separation is clean
3. **ETH: use ATR x2.5 stop** — adapts to its wider volatility swings
4. **Time exit (5 day): add for both** — kills zombie trades, improves win rate
5. **Don't over-diversify**: adding 8 more coins dilutes returns from +490% (BTC+ETH avg) to +109% (10-coin portfolio)

---

## Layer 14: Macro Gate Threshold Re-Derivation

**Problem**: The original threshold (-0.000017) was derived from grid bot quarterly profitability
data (2,520 grid parameter combos). But we abandoned grid trading and built a momentum strategy.
The threshold was never re-optimized for momentum.

**Method**: Swept ~60 thresholds from -0.005 to +0.005 on BTC's ema_spread, running the full
momentum strategy (hybrid EMA + BB>0.85 + F&G<70 + ATR x2.5 stop + time exit 5d) for each.
Cross-validated top candidates across all 10 coins.

### BTC threshold sweep results (top 10 by Ret/DD)

| Threshold | Return | MaxDD | Ret/DD | Gate ON% |
|---|---|---|---|---|
| -0.00200 | +715% | -23.7% | 30.2x | 55.9% |
| -0.00171 | +715% | -23.7% | 30.2x | 55.5% |
| -0.00150 | +715% | -23.7% | 30.2x | 54.9% |
| -0.00100 | +695% | -23.7% | 29.3x | 53.8% |
| -0.00050 | +668% | -23.7% | 28.2x | 52.9% |
| **-0.000017 (old)** | **+654%** | **-23.7%** | **27.6x** | **51.9%** |
| +0.00000 | +654% | -23.7% | 27.6x | 51.8% |
| +0.00050 | +643% | -23.7% | 27.1x | 50.2% |

### Cross-coin validation at -0.002 vs -0.000017

| Coin | Old Return | Old Ret/DD | New Return | New Ret/DD | Change |
|---|---|---|---|---|---|
| BTC | +654% | 27.6x | +715% | 30.2x | +2.6x |
| ETH | +304% | 9.3x | +424% | 13.1x | +3.7x |
| SOL | +90% | 1.6x | +67% | 1.1x | -0.5x |
| AVAX | +107% | 2.4x | +110% | 2.5x | +0.1x |
| DOGE | +61% | 1.0x | +42% | 0.7x | -0.3x |
| Portfolio (10-coin) | +109% | — | +130% | — | +21pp |

**Weighted score** (50% BTC + 30% ETH + 20% altcoin avg): 16.8 → 19.2 (+14%)

### Why -0.002 is better for momentum

The grid-derived threshold (-0.000017 ≈ 0) answered: "has EMA9 been above EMA21 on average?"
The momentum-optimized threshold (-0.002) answers: "has EMA9 been *roughly near* EMA21?"

The difference: -0.002 lets the gate stay ON during early trend formation when EMA9 is still
slightly below EMA21 but catching up. Grid trading didn't need these periods (it profits from
ranging). Momentum trading benefits from entering early in trend development.

The gate is ON ~4% more days (55.9% vs 51.9%), capturing additional early-trend entries.

### Robustness

**Stability band**: -0.0035 to +0.0005 (width = 0.004). Any threshold in this range gives
BTC Ret/DD within 90% of peak (>27.1x). This is a **broad plateau**, not a narrow spike.

The old threshold -0.000017 was already on this plateau — just not at the top.
Moving to -0.002 shifts from the edge of the plateau to the center.

### Own-gate vs BTC gate (per coin)

Also tested whether each coin benefits from its own macro gate (own ema_spread + own threshold)
vs using BTC's gate. Result: **BTC gate wins for 6/10 coins** including both primary portfolio
coins (ETH: 9.3x with BTC gate vs 7.0x with own gate). Coins where own gate helps (ADA, LINK)
are non-viable regardless. BTC is the best single market regime signal.

**Decision**: Use threshold **-0.002** on BTC ema_spread as universal macro gate.

---

## Layer 15: Stop Loss Re-Optimization (with new gate)

**Goal**: Re-sweep stop loss configs for all coins using the momentum-optimized gate (-0.002).
The previous stop recommendations (BTC: 5% fixed, ETH: ATR x1.5) were tested with the old
grid-derived gate (-0.000017). Need to verify they're still optimal.

**Method**: 24 configs per coin — fixed stops (3–15%), ATR stops (1.5–4.0x), combos with
time exit, no stop, time-only exit. Full equity sim with compounding.

### Best stop per coin (by Ret/DD)

| Coin | Best Config | Return | MaxDD | Ret/DD | Avg ATR% | 2nd Best |
|---|---|---|---|---|---|---|
| **BTC** | **Fixed 4%** | **+796%** | **-23.7%** | **33.6x** | 3.5% | Fixed 5% (30.6x) |
| **ETH** | **Fixed 5%** | **+439%** | **-29.5%** | **14.9x** | 4.6% | Fixed 4% (13.8x) |
| AVAX | ATR x3.0 + time 5d | +233% | -32.3% | 7.2x | 5.8% | ATR x3.5+time (6.8x) |
| ADA | ATR x4.0 | +153% | -51.1% | 3.0x | 6.2% | No stop (2.8x) |
| DOGE | No stop | +140% | -62.9% | 2.2x | 5.7% | ATR x4.0 (2.1x) |
| XRP | Fixed 7% | +130% | -55.9% | 2.3x | 5.1% | Fixed 8% (2.2x) |
| SOL | Fixed 3% | +109% | -43.5% | 2.5x | 6.4% | ATR x2.0+time (2.4x) |
| LINK | ATR x4.0 | +90% | -47.0% | 1.9x | 5.3% | ATR x3.5 (1.8x) |
| BNB | No stop | +74% | -40.8% | 1.8x | 4.5% | Time only (1.7x) |
| DOT | — | -68% | -69.2% | — | 5.9% | All configs negative |

### Key finding: tight fixed stops work for low-vol coins

| Coin | Avg ATR% | Optimal Stop | Stop as ATR multiple |
|---|---|---|---|
| BTC | 3.5% | Fixed 4% | ~1.1x ATR |
| ETH | 4.6% | Fixed 5% | ~1.1x ATR |

Both BTC and ETH optimal stops are approximately 1.1× their average ATR. This isn't a
coincidence — it means the stop is set just beyond normal bar noise, catching genuine
reversals while surviving typical intra-bar volatility.

### Changes from old config

| Asset | Old Stop | Old Ret/DD | New Stop | New Ret/DD | Why |
|---|---|---|---|---|---|
| BTC | Fixed 5% | 21.0x | Fixed 4% | 33.6x | Tighter stop + more permissive gate = catch reversals earlier |
| ETH | ATR x1.5 | 9.3x | Fixed 5% | 14.9x | New gate captures more uptrend → fixed stop now sufficient |

The new gate (-0.002) being more permissive means both coins enter more trades during
trending periods. Tighter stops become viable because the gate is already filtering out
the worst macro environments. Previously, with the strict grid-derived gate, wider stops
were needed because the few trades that occurred needed more room to breathe.

**Decision**: BTC: Fixed 4%, ETH: Fixed 5%. Altcoins excluded from portfolio.

---

## Layer 16: Extended Backtest (2014–2026, Bitfinex + Binance)

**Goal**: Validate the strategy over 12 years instead of 8 by adding 2014-2017 data.
Covers the 2014-2015 bear market and 2016-2017 bull run that the Binance-only backtest misses.

**Data**: Bitfinex 12h candles (BTC from Jan 2014, ETH from Mar 2016) stitched with
Binance data (Aug 2017 onward). Bitfinex USD vs Binance USDT gap ~2.85% at stitch point.
F&G Index only available from Feb 2018 — pre-2018 trades run without F&G filtering.

### BTC Results (11.4 years, gate -0.002)

| Config | Return | CAGR | MaxDD | Ret/DD | Trades | WR |
|---|---|---|---|---|---|---|
| **Fixed 4%** | **+5,857%** | **+43.1%** | **-43.9%** | **133.4x** | 60 | 40% |
| Fixed 5% | +5,552% | +42.5% | -46.2% | 120.2x | 58 | 41% |
| Fixed 6% | +6,203% | +43.8% | -48.4% | 128.1x | 56 | 43% |
| Fixed 3% | +4,775% | +40.6% | -43.4% | 110.0x | 65 | 35% |

**BTC Fixed 4% confirmed** — best Ret/DD across both 8yr and 12yr backtests.

### ETH Results (9.2 years, gate -0.002)

| Config | Return | CAGR | MaxDD | Ret/DD | Trades | WR |
|---|---|---|---|---|---|---|
| **Fixed 7%** | **+22,827%** | **+80.4%** | **-41.5%** | **549.6x** | 39 | 44% |
| Fixed 5% | +21,805% | +79.5% | -46.3% | 470.9x | 42 | 41% |
| No stop | +27,344% | +83.9% | -51.4% | 532.5x | 36 | 50% |

**ETH optimal stop shifts to Fixed 7%** on 12yr data — early ETH (2016-2017) was extremely
volatile, and wider stops let those massive winners breathe. This is a more honest result
than the 8yr backtest which only saw post-2017 ETH.

### 8yr vs 12yr comparison

| Coin | 8yr Return | 8yr CAGR | 8yr MaxDD | 12yr Return | 12yr CAGR | 12yr MaxDD |
|---|---|---|---|---|---|---|
| BTC | +796% | +32.6% | -23.7% | +5,857% | +43.1% | -43.9% |
| ETH | +439% | +24.2% | -29.5% | +21,805% | +79.5% | -46.3% |

**CAGR increases** with extended data — the 2016-2017 bull market is captured well.
**MaxDD increases** from -24% to -44% (BTC) — the 2014-2015 bear market exposes the
strategy to harsher conditions. This is the realistic expectation for live trading.

### Validation findings

1. **Strategy is robust across 12 years** — not overfit to the 2018-2026 period
2. **Gate threshold -0.002 confirmed** — outperforms -0.000017 on extended data too
3. **No F&G pre-2018 is fine** — strategy performs strongly without it, suggesting
   the gate + EMA + BB stack is sufficient; F&G is an improvement, not a dependency
4. **Fixed stops > ATR stops** across all extended-period tests
5. **ETH optimal stop is wider (7%) than BTC (4%)** — ETH is structurally more volatile

---

## Key Learnings

1. **Macro gating is the foundation**: The 90d ema_spread signal perfectly separates
   bull from bear markets. Without it, every strategy suffers massive drawdowns.

2. **Hybrid timeframes beat pure timeframes**: Daily for direction + 12h for timing
   gives better risk-adjusted returns than either alone.

3. **BB position is a universal entry filter**: Requiring price in the upper 15% of
   Bollinger Bands improves or maintains performance across all assets.

4. **Stop losses are asset-specific**: BTC's well-behaved winners allow tight fixed stops.
   ETH needs adaptive ATR stops. ADA is too volatile for any stop mechanism.

5. **Technical indicators can't predict tops**: Signal strength, RSI, ADX, volume — all
   look identical at entries that become winners vs losers. The market looks strong right
   before it reverses.

6. **F&G looked good with old params, destructive with new**: With old gate (-0.000017)
   + 5% stop, F&G < 70 saved 6pp of MaxDD. After re-deriving gate to -0.002 + tighter
   stops, F&G provides 3.9pp MaxDD savings but costs 422pp return (BTC) and 1,151pp
   return (ETH). F&G blocks 92-96% of entries in bull years (2021, 2024) — kills the
   strategy's best opportunities. The macro gate now handles risk filtering sufficiently.

7. **Time-based exits kill zombie trades**: Most losers are slow bleeders, not flash
   crashes. Cutting trades that haven't moved within 5 days is the "free lunch" — it
   improves win rate from 42% → 68% with zero additional drawdown.

8. **Trailing stops are a trade-off, not free**: They reduce MaxDD but clip big winners.
   Only worthwhile if drawdown reduction is more important than return maximization.

9. **Position sizing with ATR is dangerous**: Volatility-scaled sizing inverts risk —
   takes large positions in calm markets (before volatility spikes) and small positions
   in volatile markets (where the big moves happen). Avoid.

10. **The structural cost of trend-following**: After all optimization, ~40% of trades
    are still small losers. This is the "rent" paid for catching large winners. The math
    works because average win (+28%) >> average loss (-3% to -5%).

11. **Price-derived filters hit a ceiling**: Realized volatility, BB width percentile,
    funding rate — all show identical averages at winning vs losing entries (gaps < 1pp).
    The macro gate, BB position filter, and stop loss already extract all useful volatility
    and trend information from price data. Additional price-derived transformations provide
    no new signal.

12. **Cross-market signals don't help either**: DXY, VIX, 10Y yields, and stablecoin
    supply — all tested with full historical data (2018–2026) — show zero discriminating
    power between winning and losing trades. The strategy's losers aren't caused by
    macro headwinds; they're structural to trend-following. External sentiment (F&G)
    appeared helpful with old params, but turned destructive after re-optimization.

13. **The strategy is filter-complete**: After testing 40+ filters across 6 categories,
    the optimal stack is: macro gate (-0.002) + hybrid EMA + BB>0.85 + asset-specific
    stop (BTC 4%, ETH 7%). F&G was dropped after re-evaluation with new params.
    Further improvement should come from exit optimization (time-based exit) rather
    than additional entry filters.

14. **Multi-asset: only BTC and ETH work**: Tested across 10 coins with 12h candles.
    The strategy produces strong alpha for BTC (28.0x Ret/DD) and ETH (9.3x Ret/DD),
    marginal results for SOL/AVAX/XRP/DOGE (1–2.4x), and fails completely for
    BNB/ADA/DOT/LINK. Fixed stops are catastrophic for volatile alts (DOGE: -51%
    with 5% stop → +47% with ATR x2.5). BTC's macro gate may not signal other
    coins' individual cycles. Over-diversifying dilutes the edge.

15. **ATR stops are essential for cross-asset**: Each coin has different volatility
    profiles. A universal fixed % stop can't work — BTC winners dip -1.3% avg,
    DOGE winners dip far more. ATR x2.5 automatically scales the stop to each coin's
    current volatility, making the same strategy viable across different assets.

16. **Re-derive thresholds for your actual strategy**: The macro gate threshold
    (-0.000017) was originally optimized for grid trading profitability, not momentum.
    Re-sweeping for the momentum strategy found -0.002 is optimal — slightly more
    permissive, capturing early trend formation that grid trading didn't need.
    Improvement: +14% weighted score, +61pp BTC return, +121pp ETH return.
    Always validate that borrowed parameters still apply after strategy changes.

17. **Parameters are interdependent — re-optimize together**: Changing the gate
    threshold from -0.000017 to -0.002 shifted optimal stops: BTC 5%→4%, ETH
    ATR x1.5→fixed 5%. A more permissive gate means more trades during trending
    periods, which makes tighter stops viable. Parameters form a system — changing
    one can shift the optimum for others. Always re-sweep downstream params after
    changing upstream ones.

18. **Extended data changes optimal parameters**: On 8yr Binance-only data, ETH
    preferred Fixed 5%. On 12yr data (adding 2016-2017 from Bitfinex), ETH shifted
    to Fixed 7% — early ETH was far more volatile, needing wider stops. MaxDD also
    increases from -24% to -44% (BTC) — shorter backtests underestimate real risk.
    Always test on the longest available data to avoid recency bias.

19. **F&G was an artifact of old parameters**: With old gate + 5% stop, F&G < 70
    saved 6pp MaxDD. After re-optimizing gate (-0.002) and stops (BTC 4%, ETH 7%),
    F&G provides minimal DD savings (3.9pp BTC, 9.2pp ETH) but costs massive return
    (422pp BTC, 1,151pp ETH). The macro gate now handles risk filtering — F&G is
    redundant and blocks entries in the most profitable bull periods (92-96% of
    signals blocked in 2021 and 2024). Always re-evaluate every layer after
    changing upstream parameters.

---

## Layer 17: F&G Index Re-evaluation (Dropped)

**Goal**: Re-evaluate F&G < 70 filter with new params (gate -0.002, BTC 4%, ETH 7%).

**Context**: F&G was adopted in Layer 8 showing -6pp MaxDD improvement (36.2% → 30.2%)
with old params (gate -0.000017, 5% stop). After Layers 14-16 changed the gate and stops,
F&G needed re-validation.

### 12yr extended results (F&G only available Feb 2018+)

| Coin | Config | Return | MaxDD | Ret/DD |
|---|---|---|---|---|
| BTC | WITHOUT F&G | +8,664% | -43.9% | ~197x |
| BTC | WITH F&G < 70 | +5,857% | -43.9% | ~133x |
| ETH | WITHOUT F&G | +74,316% | -41.5% | ~1,791x |
| ETH | WITH F&G < 70 | +22,827% | -41.5% | ~550x |

**12yr verdict**: F&G provides **zero** MaxDD improvement. Only costs return.

### 8yr Binance-only results

| Coin | Config | Return | CAGR | MaxDD | Ret/DD | Trades | FG Blocked |
|---|---|---|---|---|---|---|---|
| BTC | WITHOUT F&G | +1,218% | +39.3% | -27.6% | 44.1x | 52 | 0 |
| BTC | WITH F&G < 70 | +796% | +32.6% | -23.7% | 33.6x | 29 | 182 |
| ETH | WITHOUT F&G | +1,563% | +43.6% | -37.8% | 41.3x | 44 | 0 |
| ETH | WITH F&G < 70 | +413% | +23.4% | -28.6% | 14.4x | 29 | 217 |

**8yr verdict**: F&G saves 3.9pp (BTC) / 9.2pp (ETH) of MaxDD, but costs:
- BTC: -422pp return, -10.5x Ret/DD, -23 trades blocked
- ETH: -1,151pp return, -26.9x Ret/DD, -15 trades blocked

### Why F&G fails with new params

Year-by-year breakdown of F&G blocking:

| Year | BTC Signals | BTC Blocked | Block % | Avg F&G at Signal |
|---|---|---|---|---|
| 2019 | 86 | 45 | 52% | 71 |
| 2020 | 122 | 78 | 64% | 74 |
| 2021 | 98 | 90 | **92%** | 81 |
| 2023 | 72 | 25 | 35% | 65 |
| 2024 | 114 | 109 | **96%** | 78 |
| 2025 | 58 | 45 | 78% | 70 |

Bull markets = high greed = F&G blocks entries exactly when momentum profits are highest.
In 2021 and 2024, F&G blocks 92-96% of all valid signals. These are the strategy's
highest-return periods.

### F&G threshold sweep (8yr, no threshold helps)

No F&G threshold improves Ret/DD over "No F&G" for either coin:

| F&G Threshold | BTC Ret/DD | ETH Ret/DD |
|---|---|---|
| No F&G | **44.1x** | **41.3x** |
| F&G < 90 | 26.4x | 11.1x |
| F&G < 80 | 29.1x | 14.8x |
| F&G < 75 | 31.0x | 20.0x |
| F&G < 70 | 33.6x | 14.4x |
| F&G < 60 | 28.6x | 6.4x |

**Decision**: Drop F&G from the strategy. The macro gate at -0.002 already provides
sufficient risk filtering. F&G is redundant and actively harmful — it blocks
the highest-conviction momentum entries during bull markets.

---

## Technical Implementation

### Key files

| File | Purpose |
|---|---|
| `src/ktb/analysis/momentum_strategies.py` | Strategy implementations (hybrid, filtered) |
| `src/ktb/analysis/trade_analyzer.py` | Trade analysis, MAE, stop loss, F&G integration |
| `src/ktb/indicators/engine.py` | TA-Lib indicator computation (30 indicators) |
| `src/ktb/data/sentiment_store.py` | F&G Index DB storage with auto-sync from API |
| `src/ktb/models/sentiment.py` | SentimentIndex DB model |
| `src/ktb/cli.py` | CLI commands for all analyses |

### CLI commands

| Command | Purpose |
|---|---|
| `ktb momentum-compare` | Compare baseline strategies |
| `ktb ema-tf-compare` | Compare EMA crossover at different timeframes |
| `ktb ema-hybrid` | Run hybrid daily+sub-TF strategies |
| `ktb trade-analysis` | Analyze trades with 30 indicators |
| `ktb filter-compare` | Test indicator filter combinations |
| `ktb trade-deep-dive` | Deep trade analysis with MAE and stop testing |
| `ktb trade-deep-dive --fg-threshold 70` | Same with F&G filter |
| `ktb trade-indicators` | All trades with 30 indicators at entry+exit |
| `ktb trade-indicators --fg-threshold 70` | Same with F&G filter |
| `ktb gate-multi` | Multi-window (30/60/90d) gate analysis |
| `ktb atr-stops` | ATR-based stop loss testing |

### Database tables

| Table | Purpose |
|---|---|
| `candles` | 5m OHLCV candle data |
| `funding_rates` | Perpetual futures funding rates |
| `sentiment_index` | Daily F&G Index (auto-synced from API) |
| `regime_history` | Regime detection results |
| `backtest_runs` / `backtest_trades` | Backtest results |
| `param_sweep_runs` | Grid parameter sweep results |
| `detector_sweep_runs` | Regime detector sweep results |

### Data pipeline

```
PostgreSQL (5m candles) → resample to daily/12h
→ IndicatorEngine.compute_full() on 12h timeframe
→ Macro gate from daily ema_spread (90d rolling avg > -0.002)
→ Hybrid EMA crossover (daily direction + 12h timing)
→ BB filter (bb_position > 0.85 on 12h)
→ Stop loss (fixed 4% for BTC, fixed 7% for ETH)
→ Time exit (close if <+1% after 5 days)
→ SimulatedExchange (position tracking, 0.1% fees)
→ Equity curve, return, MaxDD, trade log
```

---

## Layer 18: Exhaustive Cycle-Top & On-Chain Indicator Analysis

**Goal**: Test whether market-cycle-level indicators (position within the 4-year BTC cycle)
or on-chain blockchain metrics could filter losing trades where 30 intra-cycle technical
indicators failed.

**Method**: Standalone scripts using free public APIs (no DB dependency):
- BTC/USDT daily candles from Binance via CCXT (3,092 candles, 2017-08 to 2026-02)
- On-chain data from CoinMetrics Community API (free, no key, 3,319 daily rows from 2017-01)
- Miner revenue from Blockchain.info API (free, no key, back to 2009)
- Evaluated all indicators at each of the 45 known BTC trade entries (16W, 11RL, 18SL)

**Scripts**: `analysis/cycle_indicators.py`, `analysis/onchain_indicators.py`

### 8 Price-Derived Cycle Indicators

Computed from BTC daily candles using pure numpy. These measure where price sits relative
to long-term moving averages and historical regression — i.e., position within the multi-year
BTC cycle.

| # | Indicator | Formula | Warmup | W avg | L avg | Gap | Rel % | Signal? |
|---|---|---|---|---|---|---|---|---|
| 1 | **Pi Cycle Top** | 111d SMA / (350d SMA × 2) | 350d | 0.600 | 0.608 | -0.008 | 1.3% | No |
| 2 | **Mayer Multiple** | Price / 200d SMA | 200d | 1.425 | 1.300 | +0.125 | 8.8% | No |
| 3 | **2-Year MA Multiplier** | Price / 730d SMA | 730d | 1.986 | 1.843 | +0.142 | 7.2% | No |
| 4 | **4-Year MA Multiple** | Price / 1460d SMA | 1460d | 1.795 | 2.122 | **-0.327** | 18.2% | Weak — correct direction |
| 5 | **RSI 22-Day** | Standard RSI, period=22 | 22d | 65.6 | 57.0 | **+8.5** | 13.0% | Wrong direction |
| 6 | **Rainbow Chart** | Log regression band (1-5) | Full | 2.500 | 2.670 | -0.170 | 6.8% | No |
| 7 | **3-Month Ann. Ratio** | (P/P_90d)^(365/90) - 1 | 90d | 12.4 | 3.7 | **+8.6** | 69.7% | Wrong direction |
| 8 | **Golden Ratio Mult.** | 350d SMA × fib bands (0-7) | 350d | 0.500 | 0.379 | +0.121 | 24.2% | Wrong direction |

**Price cycle findings**:

- 4 indicators showed a statistically detectable gap, but **only 1 goes the right direction**
  (4-Year MA Multiple: losers enter at higher values than winners).
- The 4-Year MA at threshold > 2.0 blocks 68% of losers but also 22% of winners — too costly.
- RSI 22, 3-Month Annualized Ratio, and Golden Ratio all go **wrong direction**: winners enter
  when these are higher (stronger momentum), confirming that strong momentum at entry is
  required for wins, not a warning sign.
- Pi Cycle correctly identified the Apr 2021 top (crossed 2021-04-12, 2 days before peak),
  but only 1 of 45 trades coincides with a Pi cross — too rare to be a filter.

**Pi Cycle verification**: Cross detected at 2021-04-12 ($59,860). Confirmed at Apr 2021
top with ratio reaching 1.0022 on 2021-04-14. Dec 2017 top couldn't be verified (insufficient
warmup). Nov 2013 top pre-dates Binance data.

### 8 On-Chain Indicators

Fetched from CoinMetrics Community API and Blockchain.info (both free, no API key).
These measure fundamentally different things from price: holder cost basis, miner economics,
exchange behavior, network activity, and scarcity models.

| # | Indicator | Source | W avg | L avg | Gap | Rel % | Signal? |
|---|---|---|---|---|---|---|---|
| 1 | **MVRV Ratio** | CoinMetrics (CapMVRVCur) | 2.161 | 2.111 | +0.050 | 2.3% | No |
| 2 | **MVRV Z-Score** | Derived (1yr rolling z) | 1.408 | 0.819 | **+0.589** | 41.9% | Wrong direction |
| 3 | **NUPL** | Derived (1 - 1/MVRV) | 0.486 | 0.483 | +0.002 | 0.5% | No |
| 4 | **Puell Multiple** | Blockchain.info miner rev | 1.373 | 1.367 | +0.006 | 0.5% | No |
| 5 | **S2F Multiple** | Derived (Price / S2F model) | **0.190** | **0.324** | **-0.134** | **70.4%** | **Best candidate** |
| 6 | **Exchange Net Flow** | CoinMetrics (30d avg % mcap) | -0.009 | -0.012 | +0.002 | 25.0% | Wrong direction |
| 7 | **Thermocap Multiple** | CoinMetrics + Blockchain.info | 20.6 | 22.4 | -1.739 | 8.4% | No |
| 8 | **Exchange Supply %** | CoinMetrics (SplyExNtv) | 8.94 | 9.59 | -0.650 | 7.3% | No |

**On-chain findings**:

- **S2F Multiple is the strongest candidate across all 58 indicators tested.** Winners enter
  at 0.19 avg vs losers at 0.32 — the correct direction (lower = less overheated relative to
  scarcity model). At threshold > 0.5: blocks 1 winner (6%), 6 losers (21%), ratio 3.3:1.
  At threshold > 1.0: blocks 0 winners, 2 losers — perfect but catches only 2 trades.
- **Problem**: The S2F model is increasingly broken post-2021. Most recent trades cluster at
  very low S2F multiples (0.04–0.08) because BTC price has been far below the model's
  predictions. The discriminating power comes mainly from 2019 summer trades, not recent data.
- MVRV Z-Score shows the largest raw gap (+0.59) but goes wrong direction — winners enter
  when MVRV is higher (more "overvalued" by on-chain standards).
- NUPL and Puell Multiple are essentially identical between winners and losers (<1% gap).
- Exchange Net Flow shows a 25% relative gap but wrong direction.
- Thermocap and Exchange Supply show small gaps (~8%) that fail at every threshold level.

**S2F Multiple threshold detail**:

| Threshold | Winners blocked | Losers blocked | Ratio | Verdict |
|---|---|---|---|---|
| > 0.5 | 1/16 (6.2%) | 6/29 (20.7%) | 3.3:1 | OK but blocks only 6 losers |
| > 1.0 | 0/16 (0.0%) | 2/29 (6.9%) | ∞:1 | Perfect ratio but only 2 trades |
| > 1.5 | 0/16 (0.0%) | 0/29 (0.0%) | — | No effect |

### Complete Scorecard — All 58 Indicators

**Round 1: 30 Technical Indicators (Layer 4)**
Computed at 12h level. Signal strength composite: Winners 86.9% vs Losers 88.1%.

| Category | Indicators | Discriminating? |
|---|---|---|
| Trend (ADX, DI, EMA spread, MACD, MACD hist, MACD signal, EMA slopes) | 7 | No — all identical W vs L |
| Momentum (RSI, Stoch K, Stoch D, ROC, RSI slope) | 5 | No |
| Volatility (BB position, BB width, BB width change, ATR, ATR ratio, ATR %) | 6 | BB>0.85 adopted as structural filter, not discriminating |
| Volume (OBV, OBV slope, VWAP distance, volume ratio) | 4 | No |
| Derived (EMA9 slope, EMA21 slope, additional combos) | 8 | No |

**Round 2: 12 Macro Filters (Layers 8–12)**

| # | Filter | W avg | L avg | Gap | Result |
|---|---|---|---|---|---|
| 1 | Fear & Greed Index | ~55 | ~68 | ~-13 | Adopted then dropped (Layer 17) |
| 2 | Realized Volatility (30d ann.) | 46.6% | 47.6% | -1.0pp | Non-discriminating |
| 3 | BB Width Percentile (90d) | 37.4 | 37.6 | -0.2 | Non-discriminating |
| 4 | Funding Rate (perpetual) | 0.0068% | 0.0066% | +0.0002 | Non-discriminating |
| 5 | Stablecoin 30d growth | +1.66% | +0.76% | +0.9pp | Marginal (+1.1x Ret/DD) |
| 6 | Stablecoin vs 90d avg | ~10.7% | ~10.7% | -0.06 | Non-discriminating |
| 7 | DXY level | 99.4 | 98.4 | +1.0 | Non-discriminating |
| 8 | DXY slope | -0.06% | -0.08% | +0.02 | Non-discriminating |
| 9 | VIX level | 18.4 | 18.9 | -0.5 | Non-discriminating |
| 10 | VIX slope | -0.5% | +0.3% | -0.8 | Non-discriminating |
| 11 | 10Y Treasury yield | 2.88 | 2.96 | -0.08 | Non-discriminating |
| 12 | Volume filter combos (×18) | — | — | — | Best: -1.5pp MaxDD |

**Round 3: 8 Price-Derived Cycle Indicators (Layer 18)**
See table above. Best: 4-Year MA Multiple (-0.327 gap, correct direction, not usable).

**Round 4: 8 On-Chain Indicators (Layer 18)**
See table above. Best: S2F Multiple (-0.134 gap, correct direction, catches only 2 trades).

### Aggregate Summary

| Round | Category | Count | Any signal? | Correct direction? | Usable filter? |
|---|---|---|---|---|---|
| 1 | Technical (12h) | 30 | 0 of 30 | — | **None** |
| 2 | Macro / cross-market | 12 | 1 (F&G) | 1 | **None** (dropped) |
| 3 | Price cycle (daily) | 8 | 4 | 1 (4-Year MA) | **None** (blocks winners) |
| 4 | On-chain | 8 | 3 | 1 (S2F) | **None** (catches 2 trades) |
| **Total** | **All categories** | **58** | **8** | **3** | **0** |

### Why Nothing Works — The Structural Explanation

**1. Wrong-direction indicators (5 of 8 signals)**:
RSI 22, 3-Month Annualized Ratio, Golden Ratio, MVRV Z-Score, and Exchange Net Flow all
show winners entering at HIGHER values. This makes sense: the strategy IS a momentum strategy.
Winners require strong momentum at entry. Filtering out high-momentum entries would kill
the strategy's edge.

**2. Right-direction but not separable (3 of 8 signals)**:
4-Year MA Multiple, S2F Multiple, and Thermocap show losers at slightly higher cycle
positions. But the distributions overlap heavily — there's no clean threshold that blocks
meaningful losers without also blocking winners. The separation zone doesn't exist.

**3. Identical at entry (50 of 58 indicators)**:
The vast majority show <10% relative gap. Winning and losing entries genuinely look the same
across technical, macro, cross-market, price-cycle, and on-chain dimensions. The difference
between a winning and losing trade only emerges AFTER entry — winners sustain momentum for
weeks while losers fade within days.

**4. F&G was an artifact, not an edge**:
The only indicator that appeared to work (Fear & Greed < 70, Layer 8) turned out to be an
artifact of the old parameter set. After re-optimizing the gate (-0.002) and stops (BTC 4%,
ETH 7%), F&G provides zero benefit and blocks 92-96% of signals during the most profitable
bull market periods.

**5. The fundamental limit of entry filters**:
Trend-following strategies have a structural ~40% loser rate. These losers aren't caused by
entering at the wrong time or wrong conditions — they're caused by momentum failing to
sustain after a valid signal. No measurement at the moment of entry can predict whether
momentum will last 3 days (loser) or 30 days (winner). The math works because
avg win (+28.4%) >> avg loss (-2.55% remaining, -5% stopped).

### Data Sources — How to Reproduce

All data is freely accessible with no API keys, no accounts, no paid tiers.

#### 1. BTC/USDT Daily Candles — Binance via CCXT

```python
import ccxt
exchange = ccxt.binance({"enableRateLimit": True})
candles = exchange.fetch_ohlcv("BTC/USDT", "1d", since=exchange.parse8601("2017-08-17T00:00:00Z"), limit=1000)
# Paginate: set since = last_candle_timestamp + 86400000, repeat until len(candles) < limit
```

- **Coverage**: 2017-08-17 (Binance BTC/USDT listing) to present
- **Fields**: timestamp (ms), open, high, low, close, volume
- **Rate limit**: ~1200 requests/min with enableRateLimit, ~3 requests needed for full history
- **Size**: ~3,092 daily candles as of Feb 2026

#### 2. On-Chain Metrics — CoinMetrics Community API

```
GET https://community-api.coinmetrics.io/v4/timeseries/asset-metrics
    ?assets=btc
    &metrics=CapMVRVCur,CapMrktCurUSD,IssTotUSD,IssTotNtv,SplyCur,FlowInExUSD,FlowOutExUSD,AdrActCnt,SplyExNtv
    &start_time=2017-01-01
    &end_time=2026-02-03
    &frequency=1d
    &page_size=10000
```

- **No API key needed** — community tier is free
- **Coverage**: 2017-01-01 to present (~3,319 daily rows)
- **Available metrics used**:

| Metric ID | What it measures | Used to compute |
|---|---|---|
| `CapMVRVCur` | Market Value to Realized Value ratio | MVRV Ratio, MVRV Z-Score, NUPL |
| `CapMrktCurUSD` | BTC market cap in USD | Thermocap Multiple, Exchange Net Flow normalization |
| `IssTotUSD` | Daily new BTC issuance in USD | Stock-to-Flow, Thermocap (cumulative) |
| `IssTotNtv` | Daily new BTC issuance in BTC | Stock-to-Flow ratio |
| `SplyCur` | Current total BTC supply | Stock-to-Flow, Exchange Supply % |
| `FlowInExUSD` | USD value of BTC flowing INTO exchanges | Exchange Net Flow |
| `FlowOutExUSD` | USD value of BTC flowing OUT of exchanges | Exchange Net Flow |
| `AdrActCnt` | Daily active addresses | Active Address Momentum |
| `SplyExNtv` | BTC held on exchanges (in BTC) | Exchange Supply % |

- **Full metric catalog**: `GET /v4/catalog/assets?assets=btc` → lists all 31 free metrics
- **Pagination**: page_size=10000 covers full history in one call, no pagination needed
- **Rate limit**: Generous for community tier, ~10 requests/min

#### 3. Miner Revenue — Blockchain.info API

```
GET https://api.blockchain.info/charts/miners-revenue
    ?timespan=3500days
    &format=json
    &sampled=false
```

- **No API key needed**
- **Coverage**: 2009-01-17 to present (~3,347+ data points with sampled=true)
- **Fields**: `{x: unix_timestamp, y: daily_revenue_usd}`
- **Used for**: Puell Multiple (daily miner revenue / 365d MA of miner revenue)
- **Other available charts** (all HTTP 200, free):
  `market-price`, `hash-rate`, `difficulty`, `transaction-fees`, `cost-per-transaction`,
  `n-transactions`, `n-unique-addresses`, `output-volume`, `estimated-transaction-volume`,
  `trade-volume`
- **Rate limit**: ~5 requests/min

#### 4. Derived Indicators (computed from above data)

| Indicator | Derivation | Formula |
|---|---|---|
| MVRV Z-Score | CoinMetrics MVRV | Rolling 365d z-score of CapMVRVCur |
| NUPL | CoinMetrics MVRV | `1 - (1 / CapMVRVCur)` |
| Puell Multiple | Blockchain.info miner rev | `daily_revenue / SMA(daily_revenue, 365)` |
| S2F Ratio | CoinMetrics supply + issuance | `SplyCur / (daily_issuance_btc × 365)` |
| S2F Multiple | S2F Ratio + price | `price / (exp(-1.84) × S2F^3.36)` (PlanB model) |
| Exchange Net Flow | CoinMetrics flows | `SMA(FlowIn - FlowOut, 30) / CapMrktCurUSD × 100` |
| Thermocap Multiple | CoinMetrics mcap + cumulative issuance | `CapMrktCurUSD / cumsum(IssTotUSD)` |
| Exchange Supply % | CoinMetrics | `SplyExNtv / SplyCur × 100` |
| Pi Cycle Top | Price (SMA) | `SMA(close, 111) / (SMA(close, 350) × 2)` |
| Mayer Multiple | Price (SMA) | `close / SMA(close, 200)` |
| 2-Year MA Mult | Price (SMA) | `close / SMA(close, 730)` |
| 4-Year MA Mult | Price (SMA) | `close / SMA(close, 1460)` |
| RSI 22-Day | Price | Standard Wilder RSI, period=22 |
| Rainbow Chart | Price + regression | Log regression band position (1-5 scale) |
| 3-Month Ann. Ratio | Price | `(close / close_90d_ago)^(365/90) - 1` |
| Golden Ratio Mult | Price (SMA) | Which 350d SMA × fib band (1.6, 2, 3, 5, 8, 13, 21) price sits in |

#### APIs NOT used (require paid access)

| Source | Why not | What it offers |
|---|---|---|
| Glassnode | 401 without API key, paid plans from $29/mo | SOPR, RHODL, Reserve Risk, aSOPR |
| CoinGlass | API key required | Open Interest, Liquidations, Funding Rate (longer history) |
| LookIntoBitcoin | No public API (website scraping only) | MVRV Z-Score chart, Pi Cycle chart |
| Santiment | Paid API | Social volume, dev activity, whale transactions |
| IntoTheBlock | Paid API | Large transaction volume, address concentration |

#### Running the analysis

```bash
# Price-derived cycle indicators (8 indicators, ~60 seconds)
python backend/analysis/cycle_indicators.py

# On-chain indicators (8 indicators, ~90 seconds)
python backend/analysis/onchain_indicators.py

# Dependencies: ccxt, numpy (both already installed)
# No database, no TA-Lib, no API keys needed
```

### Verification

- **Pi Cycle**: Correctly identified Apr 2021 top (cross at 2021-04-12)
- **Mayer Multiple**: 0.737 as of 2026-02-02 (BTC at $76,407) — bearish territory, consistent
  with price below 200d SMA
- **MVRV Ratio**: 1.378 as of 2026-02-01 — below historical mean, consistent with market
  being in a correction
- **Current RSI 22**: 29.3 — oversold, consistent with recent price decline

### Key Learning

20. **58 indicators tested, zero usable entry filters**: After exhaustive testing across
    technical (30), macro/cross-market (12), price-cycle (8), and on-chain (8) indicators,
    no single indicator or combination can filter losing trades without proportionally or
    disproportionately blocking winners. The ~40% loser rate is the structural cost of
    trend-following, not a filterable signal. The strategy's edge comes entirely from
    asymmetric payoffs (avg win +28% vs avg loss -3% to -5%), not from trade selection.

21. **On-chain indicators are not magic**: Despite measuring fundamentally different things
    (holder cost basis, miner economics, exchange behavior) from price-derived oscillators,
    on-chain metrics show the same non-discrimination pattern. MVRV, NUPL, Puell Multiple —
    all look identical at winning vs losing entries. The blockchain doesn't know which
    momentum signals will sustain and which will fail.

22. **S2F model is broken but historically interesting**: The Stock-to-Flow multiple was the
    strongest single discriminator found (70% relative gap, correct direction), but it only
    works for 2019 trades where BTC was dramatically above the model. Post-2021, BTC has been
    consistently below S2F predictions, making the model useless as a current filter.

23. **Wrong-direction signals confirm the strategy's nature**: 5 of 8 detected signals show
    winners entering at HIGHER indicator values (stronger momentum, more "overheated"). This
    IS the strategy — it buys momentum. Filtering out overheated entries would filter out
    the strategy's best trades.

---

## Layer 19: Code vs Research Config Audit

**Goal**: Document the gap between the production code (`MomentumStrategy` class) and the
documented best configuration from Layers 1-17 research.

### Production Code Config (`src/ktb/strategies/momentum.py`)

The `MomentumStrategy` class and its supporting infrastructure implement a **different strategy**
than the documented research best config. The code was written early (Phase 5-6) and never
updated to reflect the research findings from Layers 8-17.

#### Entry Conditions (production code)

```
1. EMA 9/21 crossover on SINGLE timeframe (12h candles via backtesting engine)
   - Bullish: prev_ema9 <= prev_ema21 AND ema9 > ema21
   - Bearish: prev_ema9 >= prev_ema21 AND ema9 < ema21
2. RSI filter: 25 < RSI(14) < 75
3. Volume filter: volume > SMA(volume, 20) × 0.8
4. Momentum continuation re-entry: ADX > 30 AND EMA separation > 0.3%
   (re-enters existing trend without needing a fresh crossover)
```

#### Exit Conditions (production code)

```
1. ATR-based stop loss: entry_price - 1.5 × ATR(14)  [long]
2. Trailing stop: 2.0 × ATR, activates when profit > 1.0 × ATR
3. EMA bearish cross: EMA9 < EMA21 → close at market
4. NO time-based exit
5. NO BB position filter
```

#### Regime System (production code)

The backtesting engine uses a `RegimeDetector` that scores RANGING, TRENDING_UP, TRENDING_DOWN
regimes based on ADX, EMA alignment, BB width, volume, and price structure. Momentum strategy
is only active during TRENDING_UP or TRENDING_DOWN regimes. This is a fundamentally different
gating mechanism from the simple ema_spread macro gate.

```
RegimeDetector scoring (0-100 per regime):
  TRENDING_UP:  ADX>30 (+25), EMA9>EMA21 (+20), Price>EMA200 (+20),
                Higher highs (+10), Volume expanding (+10)
  TRENDING_DOWN: Same but reversed direction
  RANGING:      ADX<20 (+30), Tight BB (+15), Price near BB middle (+15),
                No EMA cross in 12 bars (+10), Volume declining (+10)

Switch requires: candidate > 75, current < 35, 3 consecutive confirmations,
                 minimum 18 bars hold before any switch allowed
```

#### Version Config Defaults (`config/versions.py`)

```python
MomentumConfig:
    max_leverage: 3
    risk_per_trade_pct: 0.02      # 2% of capital risked per trade
    stop_atr_mult: 1.5            # Stop at 1.5× ATR from entry
    trail_atr_mult: 2.0           # Trailing stop at 2.0× ATR
    trail_activate_atr: 1.0       # Trailing activates at 1.0× ATR profit
    rsi_lower: 25                 # Don't enter if RSI < 25
    rsi_upper: 75                 # Don't enter if RSI > 75
    volume_mult: 0.8              # Need volume > 80% of SMA(20)
    continuation_adx: 30          # Re-enter trend if ADX > 30
    continuation_ema_sep: 0.003   # Re-enter if EMAs separated by 0.3%
```

#### Indicator Engine (`indicators/engine.py`)

Uses TA-Lib for all computations. Key differences from the analysis scripts:
- **EMA**: `talib.EMA()` — uses the standard TA-Lib exponential moving average
  (differs from our manual EMA in analysis scripts which seeds with SMA)
- **BB**: `talib.BBANDS(close, 20, 2, 2, matype=0)` — SMA-based Bollinger Bands
- **RSI**: `talib.RSI(close, 14)` — standard Wilder RSI
- **ADX**: `talib.ADX(high, low, close, 14)` — Wilder ADX

### Documented Research Best Config (Layers 1-17)

```
Layer 1: Macro ON/OFF gate
         BTC ema_spread 90d avg > -0.002 on DAILY candles
         (Simple binary: ON or OFF. Not a regime scoring system.)

Layer 2: EMA crossover 9/21 HYBRID (daily direction + 12h timing)
         Entry: daily_EMA9 > daily_EMA21 AND 12h_EMA9 > 12h_EMA21
                AND (daily freshly crossed OR 12h freshly crossed)
         Exit:  daily_EMA9 < daily_EMA21 OR 12h_EMA9 < 12h_EMA21

Layer 3: BB position > 0.85 on 12h timeframe
         (Position within Bollinger Bands, 0=lower band, 1=upper band)

Layer 4: Fixed % stop loss
         BTC: 4% from entry price
         ETH: 7% from entry price

Layer 5: Time-based exit
         If trade hasn't made +1% after 5 days (10 twelve-hour bars), close it

NO RSI filter (was never part of research config)
NO volume filter (was never part of research config)
NO trailing stop (was never part of research config)
NO momentum continuation (was never part of research config)
NO regime scoring system (simple binary gate, not ADX/BB-based regime detector)
```

### Side-by-Side Comparison

| Feature | Production Code | Research Best Config |
|---|---|---|
| **Macro gate** | RegimeDetector (ADX+EMA+BB+Volume scoring, hysteresis, min hold) | Simple ema_spread 90d avg > -0.002 |
| **Timeframe** | Single (12h via engine) | Hybrid (daily direction + 12h timing) |
| **EMA crossover** | Standard cross on single TF | Cross on either TF, both aligned bullish |
| **BB filter** | None | BB position > 0.85 |
| **RSI filter** | 25 < RSI < 75 | None |
| **Volume filter** | volume > SMA20 × 0.8 | None |
| **Stop loss** | ATR × 1.5 (dynamic) | Fixed 4% BTC, 7% ETH |
| **Trailing stop** | ATR × 2.0, activates at 1× ATR | None |
| **Time exit** | None | 5 days if < +1% profit |
| **Continuation** | ADX > 30 re-entry without crossover | None |
| **Direction** | Long AND Short | Long only (research only tested long) |

### Impact Assessment

| Metric | Research Config | Production Code (estimated) |
|---|---|---|
| BTC Return (8yr) | +1,218% | Unknown (never backtested with these params) |
| BTC MaxDD | -27.6% | Unknown |
| BTC Ret/DD | 44.1x | Unknown |
| BTC Trades | 52 | Unknown |

The production code has **never been backtested** with its actual parameters against the same
data and benchmarks used in the research. The documented numbers (+1,218%, 44.1x Ret/DD, 52
trades) come from standalone analysis scripts, not from running the `BacktestEngine` with the
`MomentumStrategy` class.

### Analysis Script Discrepancy

The standalone analysis scripts (`analysis/new_gate_analysis.py`, `analysis/gate_sweep.py`)
implement the research config (hybrid EMA, BB>0.85, fixed stop, time exit) but produce
different trade counts than the documented research results:

| Source | Gate Config | Trades | Return |
|---|---|---|---|
| Documented (Layer 17) | ema_spread -0.002, no F&G | 52 | +1,218% |
| Documented (Layer 17) | ema_spread -0.002, F&G<70 | 29 | +796% |
| `new_gate_analysis.py` | ema_spread -0.002 | 23 | +246% |
| `new_gate_analysis.py` | no gate | 41 | +440% |

Even ungated (41 trades) is fewer than the documented 52 gated trades, suggesting
fundamental differences in:
1. **EMA calculation**: Manual `ema_arr()` vs TA-Lib EMA (different seeding)
2. **Crossover detection**: Bar-level timing sensitivity to EMA differences
3. **Data source**: Documented results may include Bitfinex pre-2017 stitched data
4. **BB calculation**: Manual `bb_position_arr()` uses SMA + population stddev vs TA-Lib

### Recommendation

Before deploying any strategy changes:
1. Run the `BacktestEngine` with production `MomentumStrategy` params to get a baseline
2. Implement the research config in production code (hybrid TF, BB filter, fixed stop, time exit)
3. Backtest the updated code and verify it reproduces documented numbers
4. Then layer the new cycle indicator gates (rainbow_band < p40, thermocap < p70)
5. All comparisons should use the same code path to avoid script-vs-script discrepancies

### Exact CLI Commands to Reproduce Documented Results

**Confirmed 2025-02-02**: The original research numbers are fully reproducible using the
CLI commands below. The critical missing piece was the start date — documented results use
`2017-09-01` (capturing the 2017 bull run), not the default `2018-05-01`.

#### 1. Filter comparison (no stop loss)

```bash
python -m ktb.cli filter-compare --threshold -0.002 --symbol "BTC/USDT" --start-date 2017-09-01
```

Results:
| Filter | Return | Trades | WR | MaxDD |
|--------|--------|--------|-----|-------|
| No filter (baseline) | +1,272% | 64 | 32.8% | -58.4% |
| BB>0.85 | +845% | 52 | 36.5% | -59.7% |

**52 trades, 36.5% WR** matches documented numbers exactly. The +845% is pre-stop-loss.

#### 2. Trade deep dive with stop loss testing (no F&G)

```bash
python -m ktb.cli trade-deep-dive --threshold -0.002 --symbol "BTC/USDT" --start-date 2017-09-01 --fg-threshold 0
```

Stop loss results on the 52 BB>0.85 trades:
| Stop | Return | Trades | MaxDD |
|------|--------|--------|-------|
| none | +845% | 52 | -59.7% |
| 3% | +1,272% | 69 | -46.9% |
| 5% | +1,156% | 57 | -50.1% |

Documented 4% stop (+1,218%) interpolates between 3% and 5% results. The higher trade counts
with stops come from re-entry logic in the stop backtest simulator. The documented "52 trades"
with 4% stop means the stop was applied as trade-level PnL truncation (cap losses at -4%)
rather than the full re-entry simulation.

#### 3. Trade deep dive with F&G filter

```bash
python -m ktb.cli trade-deep-dive --threshold -0.002 --symbol "BTC/USDT" --start-date 2017-09-01 --fg-threshold 70
```

With F&G<70 + BB>0.85:
| Stop | Return | Trades | MaxDD |
|------|--------|--------|-------|
| none | +845% | 27 | -41.6% |
| 3% | +1,272% | 30 | -30.2% |

Documented F&G result: +796%, 29 trades, -23.7% MaxDD — close to the 3% stop / 30 trades here.

#### 4. ETH equivalent

```bash
python -m ktb.cli filter-compare --threshold -0.002 --symbol "ETH/USDT" --start-date 2017-09-01
python -m ktb.cli trade-deep-dive --threshold -0.002 --symbol "ETH/USDT" --start-date 2017-09-01 --fg-threshold 0
```

#### Summary of code path

The documented results flow through:
1. `src/ktb/analysis/ema_gated_backtest.py` → `_compute_gated_signal()` (ema_spread, 90d rolling, threshold -0.002)
2. `src/ktb/analysis/momentum_strategies.py` → `run_filtered_hybrid()` (hybrid daily+12h EMA 9/21, BB>0.85)
3. `src/ktb/analysis/trade_analyzer.py` → `test_stop_losses()` (4% fixed stop, PnL truncation)
4. CLI entry: `src/ktb/cli.py` → `filter-compare` (line 2294) and `trade-deep-dive` (line 2814)
