# KTB — Ketav Trading Bot: Strategy & Architecture Document

**Version:** 1.0
**Date:** 2026-01-31
**Status:** Pre-Implementation (Design Phase)

---

## Table of Contents

1. [Executive Summary](#1-executive-summary)
2. [Operational Setup](#2-operational-setup)
3. [Market & Instrument Selection](#3-market--instrument-selection)
4. [Capital Allocation](#4-capital-allocation)
5. [Strategy Specifications](#5-strategy-specifications)
6. [Regime Detection Engine](#6-regime-detection-engine)
7. [Position Transition System](#7-position-transition-system)
8. [Risk Management Framework](#8-risk-management-framework)
9. [Technical Architecture](#9-technical-architecture)
10. [Realistic Expectations](#10-realistic-expectations)
11. [Implementation Roadmap](#11-implementation-roadmap)

---

## 1. Executive Summary

KTB is a regime-aware, multi-strategy crypto trading bot designed to operate on Binance with $3,000 initial capital. The core innovation is its **layered transition architecture** that switches strategies based on detected market conditions without force-closing positions, minimizing switching costs.

### Core Design Principles

- **Regime-Aware:** Detect whether the market is ranging, trending, or volatile, and activate the appropriate strategy.
- **No Hard Switches:** Legacy positions are managed with tightened risk, not force-closed. Capital flows naturally as positions resolve.
- **Strategy Diversification > Pair Diversification:** At $3K, diversify across strategies (grid + momentum) not across correlated pairs (BTC + ETH + SOL).
- **Capital Preservation First:** Survive first, profit second. A blown account has zero edge.

---

## 2. Operational Setup

### Entity & Jurisdiction

| Item | Detail |
|---|---|
| **Operating Entity** | Personal trading (Phase 1) — 0% personal tax in UAE |
| **Existing LLC** | D W A O INFORMATION TECHNOLOGY L.L.C (License 993633, Dubai Mainland DET) |
| **LLC Role** | Bot development & maintenance (under existing IT activities) |
| **Trading Activity** | Personal account — no VARA license required for personal prop trading |
| **Tax Residency** | UAE — requires 183+ days/year in Dubai, obtain Tax Residency Certificate |
| **Tax Rate** | 0% on personal crypto gains |

### Future Scaling Path

| Phase | Structure | Trigger |
|---|---|---|
| Phase 1 (Current) | Personal trading | Starting now |
| Phase 2 | RAK DAO LLC | When annual profits > AED 150K (~$40K) |
| Phase 3 | DMCC or ADGM entity | When scaling to institutional-level or managing external capital |

### Regulatory Compliance

- No VARA license needed for personal trading
- If 30-day rolling volume exceeds $5M: must register with VARA and obtain NOC
- CARF reporting framework goes live Jan 2027, first info exchange 2028 — maintain full records
- India FEMA: Ensure NRI status (182+ days outside India), convert accounts to NRE/NRO, disclose foreign assets in final resident ITR

---

## 3. Market & Instrument Selection

### Why Crypto

| Factor | Score (1-10) | Rationale |
|---|---|---|
| API Quality | 9 | Binance REST + WebSocket, testnet available, ccxt library |
| Market Hours | 10 | 24/7/365 — bot never sleeps |
| Liquidity | 8 | BTC/USDT: $15B+ daily volume |
| Data Availability | 9 | Free historical data via exchange APIs |
| Barrier to Entry | 9 | Start with $100, no registration for personal algo |
| Volatility/Opportunity | 9 | 2-8% daily ATR on major pairs |
| Tax (Dubai) | 10 | 0% personal income tax |
| **Total** | **77/100** | |

### Exchange: Binance

| Metric | Value |
|---|---|
| Daily Volume | $15B+ |
| API Latency | Sub-100ms REST, ~10-50ms WebSocket |
| Maker Fee | 0.02% (with BNB discount) |
| Taker Fee | 0.04% (with BNB discount) |
| Testnet | Available for both Spot and Futures |
| Rate Limits | Weight-based system (1200 weight/min for orders) |
| Languages | Python (ccxt, python-binance), Node.js, Java |

### Instruments Used

| Instrument | Allocation | Purpose |
|---|---|---|
| **Spot (BTC/USDT)** | 73% | Grid trading — primary income in ranging markets |
| **USDT-M Perpetual Futures (SOL/USDT)** | 13% | Momentum trading — profits in trending markets |
| **Spot + Perp (BTC)** | 7% | Funding rate arbitrage — steady delta-neutral income |
| **Cash Reserve** | 7% | Emergency margin, rebalancing buffer |

### Primary Trading Pair: BTC/USDT

| Metric | Value | Why It Matters |
|---|---|---|
| Daily Volume | $15B+ | Zero slippage on any order size |
| Spread | ~0.001% | Lowest trading cost |
| Daily ATR | 2-4% | Enough movement for grid triggers |
| Historical Data | 7+ years | Most reliable backtesting |
| Correlation | Benchmark | Everything follows BTC |

### Secondary Pairs

| Pair | Role | Daily ATR | When Used |
|---|---|---|---|
| SOL/USDT | Momentum bot (perps) | 4-8% | Trending markets — higher volatility for trend capture |
| ETH/USDT | Backup grid / future expansion | 3-5% | Phase 2 when capital > $10K |

---

## 4. Capital Allocation

### Initial: $3,000

```
OPTION A: Concentrated (RECOMMENDED)
┌─────────────────────────────────────────────────┐
│                                                 │
│  CORE: Spot Grid — BTC/USDT          $2,200    │
│  (Deep grid, 30-40 levels)            73%      │
│                                                 │
│  SATELLITE: Perp Momentum — SOL/USDT   $400    │
│  (3x max leverage, trend-following)    13%      │
│                                                 │
│  BACKGROUND: Funding Rate Arb — BTC    $200    │
│  (Delta-neutral, collect funding)       7%      │
│                                                 │
│  RESERVE (untouchable)                 $200    │
│  (Emergency margin, rebalancing)        7%      │
│                                                 │
└─────────────────────────────────────────────────┘
```

### Scaling Plan

| Portfolio Size | Grid Allocation | Momentum Allocation | Arb Allocation | Pairs |
|---|---|---|---|---|
| $3,000 | $2,200 (BTC) | $400 (SOL) | $200 (BTC) | 2 |
| $10,000 | $5,000 (BTC) + $2,000 (ETH) | $1,500 (SOL) | $1,000 (BTC) | 3 |
| $30,000 | $12K (BTC) + $6K (ETH) + $3K (SOL) | $4K (SOL perp) | $3K (BTC) | 4 |
| $100,000+ | Multi-pair grids | Multi-pair momentum | Multi-pair arb | 6+ |

---

## 5. Strategy Specifications

### Strategy 1: Spot Grid Bot — BTC/USDT

**Objective:** Profit from price oscillations within a defined range.

**Mechanism:**
- Places buy orders below current price, sell orders above
- Profits from every completed buy-sell cycle (grid trigger)
- Does NOT predict direction — profits from movement

**Parameters:**

| Parameter | Value | Rationale |
|---|---|---|
| Capital | $2,200 | 73% of portfolio — primary strategy |
| Grid Range | -10% to +10% from current price | Covers typical BTC consolidation range |
| Grid Levels | 30-35 | ~$63-73 per level |
| Grid Spacing | ~0.6-0.7% between levels | Tight enough to trigger frequently |
| Order Size | ~$63-73 per grid level | $2,200 / 30-35 levels |
| Take Profit | None (grid auto-takes profit on each cycle) | Let the grid work |
| Stop Loss | -15% below grid bottom | Protects against prolonged downtrend |
| Profit Per Trigger | ~$0.44-0.51 net (after 0.04% fees round-trip) | 0.7% × $63-73 - fees |

**Grid Recalibration:**
- Recalibrate grid center every 24h if price has shifted > 5% from original center
- On recalibration: cancel unfilled orders, place new ones around current price
- Do NOT close filled positions during recalibration

**When It Works:**
- Sideways / ranging markets (ADX < 25)
- BTC consolidation phases (common for 60-70% of the time)
- Post-correction stabilization periods

**When It Fails:**
- Strong trending market (price exits grid range)
- Uptrend: Sells all positions too early, capital sits in USDT
- Downtrend: Bag-holds long positions below grid bottom
- Very low volatility: Grid triggers rarely fire, fees erode

---

### Strategy 2: Perpetual Momentum Bot — SOL/USDT

**Objective:** Capture trending moves by trading in the direction of the trend.

**Mechanism:**
- Identifies trend direction via EMA crossovers
- Goes LONG in uptrends, SHORT in downtrends on perpetual futures
- Uses leverage (3x max) to amplify returns on small capital

**Parameters:**

| Parameter | Value | Rationale |
|---|---|---|
| Capital (Margin) | $400 | 13% of portfolio — satellite strategy |
| Max Leverage | 3x | $1,200 notional max position |
| Position Size | $200-$400 notional per trade | 50-100% of allocation with leverage |
| Entry Signal | EMA 9 crosses EMA 21 (4h candles) | Standard trend-following trigger |
| Direction Filter | Price vs EMA 200 | Only long above 200 EMA, only short below |
| Confirmation | RSI not extreme (30 < RSI < 70) | Avoids entering overbought/oversold |
| Volume Filter | Volume > 20-period average | Confirms genuine move, not noise |
| Stop Loss | 1.5 × ATR from entry | Adaptive to volatility |
| Trailing Stop | 2 × ATR (activates when +1 ATR in profit) | Captures trend continuation |
| Risk Per Trade | 2% of $400 = $8 max loss | 20 consecutive losses to blow allocation |
| Max Concurrent | 1 position at a time | Simple, focused |

**Entry Logic (Pseudocode):**
```
IF ema_9 > ema_21 (bullish cross)
  AND close > ema_200 (uptrend confirmed)
  AND rsi > 30 AND rsi < 70 (not extreme)
  AND volume > sma(volume, 20) (volume confirms)
THEN:
  OPEN LONG at market
  STOP LOSS = entry - (1.5 * ATR)
  TAKE PROFIT = none (trailing stop manages exit)
```

**Exit Logic:**
```
IF trailing_stop_hit:
  CLOSE position
ELIF ema_9 < ema_21 (bearish cross):
  CLOSE long position
ELIF stop_loss_hit:
  CLOSE position (max loss = $8)
```

**When It Works:**
- Strong directional moves (ADX > 25)
- Post-breakout trends
- News-driven rallies or crashes
- SOL's higher volatility (4-8% daily) gives clearer trend signals

**When It Fails:**
- Choppy/ranging markets (whipsaw losses)
- Typical: 60-70% of trades LOSE
- Profitable because 30-40% of winners are 3-5x larger than losers
- Multiple small losses ($8 each) accumulate in ranging periods

---

### Strategy 3: Funding Rate Arbitrage — BTC

**Objective:** Earn funding payments in a delta-neutral position.

**Mechanism:**
- When perpetual futures funding rate is positive (longs pay shorts):
  - LONG $100 BTC spot (own actual BTC)
  - SHORT $100 BTC-USDT perpetual (1x, no excess leverage)
- Price movement cancels out (delta-neutral)
- You collect funding rate every 8 hours (3x per day on Binance)

**Parameters:**

| Parameter | Value | Rationale |
|---|---|---|
| Capital | $200 ($100 spot + $100 perp margin) | 7% of portfolio — background income |
| Leverage on Perp | 1x (cross margin) | Truly delta-neutral, no liquidation risk at 1x |
| Entry Condition | 8h funding rate > 0.01% | Only enter when profitable to do so |
| Exit Condition | Funding rate < 0% for 3 consecutive periods | Exit before negative funding erodes gains |
| Rebalance | When spot/perp size diverges > 5% | Keep delta-neutral |

**Expected Income:**
```
Typical positive funding: 0.01-0.03% per 8h
Per day: 0.03-0.09%
On $100 position: $0.03-0.09/day = $0.90-2.70/month
Annual equivalent: ~10-30% APR

Conservative estimate on $200 allocation: $2-5/month
```

**When It Works:**
- Sustained bullish market sentiment (funding consistently positive)
- Moderate volatility (no extreme divergence between spot and perp)

**When It Fails:**
- Funding flips negative → you pay instead of receive
- Extreme volatility → basis divergence creates temporary unrealized loss
- Very low funding rates → income doesn't cover fees to enter/exit

---

## 6. Regime Detection Engine

### Market Regimes

| Regime | Characteristics | Active Strategy | Grid Status | Momentum Status |
|---|---|---|---|---|
| **RANGING** | ADX < 25, tight Bollinger Bands | Grid bot | Active (placing orders) | Paused |
| **TRENDING UP** | ADX > 25, EMA9 > EMA21, price > EMA200 | Momentum (long) | Legacy only (no new orders) | Active (long) |
| **TRENDING DOWN** | ADX > 25, EMA9 < EMA21, price < EMA200 | Momentum (short) | Legacy only (no new orders) | Active (short) |
| **HIGH VOLATILITY** | ATR > 2x 20-period average | Defensive mode | Widen spacing, reduce size | Reduce leverage, widen stops |

### Detection Indicators (4-Hour Candles)

```
RANGING SCORE (0-100):
  ADX < 20                          → +30
  ADX < 25                          → +20
  Bollinger Width < 20-period avg   → +15
  Price within 2% of 20-SMA         → +15
  No EMA crossover in last 12 bars  → +10
  Volume declining                  → +10

TRENDING UP SCORE (0-100):
  ADX > 30                          → +25
  ADX > 25                          → +15
  EMA 9 > EMA 21                    → +20
  Price > EMA 200                   → +20
  Higher highs + higher lows (3+)   → +10
  Volume expanding on up moves      → +10

TRENDING DOWN SCORE (0-100):
  ADX > 30                          → +25
  ADX > 25                          → +15
  EMA 9 < EMA 21                    → +20
  Price < EMA 200                   → +20
  Lower highs + lower lows (3+)    → +10
  Volume expanding on down moves    → +10

HIGH VOLATILITY FLAG:
  ATR(14) > 2 × SMA(ATR(14), 20)   → Flag ON
```

### Switching Rules (Hysteresis)

```
To SWITCH TO a new regime:
  New regime score must be > 70
  AND current regime score must be < 40
  AND confirmation: signal persists for 2+ consecutive 4h candles

To STAY IN current regime:
  Current regime score must remain > 40

DEAD ZONE (score 40-70):
  No switching occurs
  Current strategy continues
  This prevents whipsaw switching
```

### Detection Frequency

- **Regime check:** Every 4-hour candle close
- **Risk check:** Every 1-hour candle close
- **Emergency check:** Real-time if price moves > 3% in 1 hour

---

## 7. Position Transition System

### Three-Layer Architecture

```
LAYER 3 (Always On):
  - Funding rate arbitrage
  - Portfolio-wide risk monitor
  - Regime detection engine

LAYER 2 (Active Strategy):
  - Receives freed capital from Layer 1
  - Places new orders for current regime
  - Managed by current regime's strategy

LAYER 1 (Legacy Positions):
  - Positions from previous regime
  - NOT force-closed
  - Managed with tightened stops
  - Capital flows to Layer 2 as positions close
```

### Transition Rules by Scenario

#### RANGING → TRENDING UP

```
Grid long positions:   KEEP (aligned with uptrend) → add trailing stop at -3%
Grid pending sells:    CANCEL (they cap upside)
Grid pending buys:     CANCEL (too far below, won't fill)
Freed capital:         → Momentum bot (long) with available funds
Switching cost:        ~$0 (positions align with new regime)
```

#### RANGING → TRENDING DOWN

```
Grid long positions:
  In profit:           CLOSE → realized gain → capital to momentum
  Small loss (< 1.5%): CLOSE → accept switching cost
  Deep loss (> 1.5%):  HOLD in Layer 1 → set stop at -3% from current
Grid pending orders:   CANCEL ALL
Freed capital:         → Momentum bot (short)
Switching cost:        ~$5-15 (from closing small-loss positions)
```

#### TRENDING → RANGING

```
Momentum position:     DON'T close → tighten trailing stop to 1.5%
                       Position exits itself when range begins
Available capital:     → Start grid bot with non-locked capital
As momentum exits:     → Capital flows to grid (add more levels)
Switching cost:        ~$0 (trailing stop manages exit naturally)
```

#### TRENDING UP → TRENDING DOWN (Reversal)

```
REQUIRES double confirmation (highest-cost false signal):
  Confirmation 1: EMA crossover bearish
  Confirmation 2: Price below EMA 200

During confirmation (1-2 candles):
  Tighten trailing stop to 1%
  Reduce position by 50%
  Move stop to breakeven if possible

After confirmed:
  Close remaining long → open short
  If false reversal: only 50% was closed, remaining profits

Switching cost:        ~$10-30 (variable, depends on position P&L)
```

#### ANY → HIGH VOLATILITY

```
Grid bot:              Widen spacing 0.7% → 1.5%, reduce size 50%
Momentum bot:          Reduce leverage 3x → 2x, widen stop to 2×ATR
Funding arb:           Check basis divergence, pause if > 2%
NO positions closed.   Parameters adjusted only.
Switching cost:        $0
```

### Monthly Switching Cost Budget

| Component | Estimated Cost | % of Portfolio |
|---|---|---|
| Position closing (misaligned) | $5-15 | 0.17-0.5% |
| Trading fees on transitions | $2-5 | 0.07-0.17% |
| False switch damage | $8-30 | 0.27-1.0% |
| **Total monthly** | **$15-50** | **0.5-1.7%** |

Acceptable: Monthly strategy returns (3-8%) far exceed switching costs (0.5-1.7%).

---

## 8. Risk Management Framework

### Non-Negotiable Rules

```
RULE 1:  Max leverage 3x on any perp position
RULE 2:  Max 2% risk per individual trade ($8 on $400 momentum allocation)
RULE 3:  Stop-loss on EVERY position, no exceptions
RULE 4:  $200 reserve untouched unless emergency margin call
RULE 5:  If portfolio drops 15% from peak → PAUSE ALL bots, manual review
RULE 6:  If single strategy drops 10% → PAUSE that strategy
RULE 7:  No meme coins, no tokens with < $200M daily volume
RULE 8:  No Martingale or position doubling — ever
RULE 9:  Backtest minimum 30 days before live deployment
RULE 10: Paper trade minimum 14 days before real capital
```

### Position Sizing

```
Grid bot:
  Per grid level = Total grid capital / Number of levels
  $2,200 / 35 levels = ~$63 per level
  Max grid exposure = $2,200 (fully filled, all levels bought)

Momentum bot:
  Margin per trade = $400 allocation × 50% = $200
  With 3x leverage = $600 notional position
  Stop loss at 1.5 × ATR ≈ 2-4% = $12-24 loss per trade
  Max consecutive losses before allocation depleted: ~17-33

Funding arb:
  $100 spot + $100 perp margin = $200 total
  Delta-neutral: no directional risk
  Basis risk only (temporary divergence)
```

### Circuit Breakers

| Trigger | Action |
|---|---|
| Portfolio -5% in 24h | Alert + reduce all position sizes by 50% |
| Portfolio -10% in 7d | Pause momentum bot, tighten grid stops |
| Portfolio -15% from peak | **PAUSE ALL BOTS** — manual review required |
| Single trade -3% | Auto-stop-loss (already built into strategy) |
| API error rate > 5% | Pause new orders, maintain existing stops |
| Exchange maintenance | Cancel pending orders, keep stops active |
| Funding rate < -0.01% for 3 periods | Close funding arb position |

### Drawdown Recovery Protocol

```
After a -15% drawdown and manual review:

1. Analyze: What caused the drawdown? Regime misdetection? Strategy flaw? Black swan?
2. Decide: Fix the issue or accept it as tail risk
3. Re-enter: Start with 50% of normal allocation
4. Scale back: If profitable for 7 days, return to full allocation
5. If drawdown repeats: Fundamental strategy review required
```

---

## 9. Technical Architecture

### Tech Stack

| Component | Technology | Rationale |
|---|---|---|
| Language | Python 3.11+ | ccxt library, rich ecosystem, rapid prototyping |
| Exchange Library | ccxt | Unified API for 100+ exchanges, easy to switch |
| Data | Binance WebSocket (real-time) + REST (historical) | Native, lowest latency |
| Database | SQLite (Phase 1) → PostgreSQL (Phase 2) | Simple start, scale later |
| Scheduling | asyncio event loop | Non-blocking, handles WebSocket + timer events |
| Deployment | Local (Phase 1) → VPS (Phase 2) | Start simple, move to cloud when stable |
| Monitoring | Logging + Telegram alerts | Real-time notifications on trades and errors |
| Backtesting | Custom engine with historical OHLCV | Validate strategies before deployment |

### System Components

```
┌─────────────────────────────────────────────────────────┐
│                      KTB SYSTEM                         │
│                                                         │
│  ┌─────────────┐  ┌──────────────┐  ┌───────────────┐  │
│  │  DATA       │  │  REGIME      │  │  STRATEGY     │  │
│  │  ENGINE     │  │  DETECTOR    │  │  MANAGER      │  │
│  │             │  │              │  │               │  │
│  │ WebSocket   │→ │ ADX, EMA,    │→ │ Grid Bot      │  │
│  │ REST API    │  │ BB, ATR,     │  │ Momentum Bot  │  │
│  │ OHLCV cache │  │ Volume       │  │ Funding Arb   │  │
│  └─────────────┘  │ Score system │  └───────┬───────┘  │
│                    │ Hysteresis   │          │          │
│                    └──────────────┘          │          │
│                                              ▼          │
│  ┌─────────────┐  ┌──────────────┐  ┌───────────────┐  │
│  │  POSITION   │  │  RISK        │  │  ORDER        │  │
│  │  MANAGER    │  │  MANAGER     │  │  EXECUTOR     │  │
│  │             │  │              │  │               │  │
│  │ Layer 1-3   │← │ Stop-losses  │← │ Binance API   │  │
│  │ Transitions │  │ Circuit break│  │ Order routing  │  │
│  │ P&L track   │  │ Position size│  │ Error handling │  │
│  └─────────────┘  └──────────────┘  └───────────────┘  │
│                                                         │
│  ┌─────────────┐  ┌──────────────┐                      │
│  │  DATABASE   │  │  ALERTS      │                      │
│  │             │  │              │                      │
│  │ Trades      │  │ Telegram     │                      │
│  │ Positions   │  │ Log files    │                      │
│  │ Regime hist │  │ Error alerts │                      │
│  │ Performance │  │ Daily P&L    │                      │
│  └─────────────┘  └──────────────┘                      │
│                                                         │
└─────────────────────────────────────────────────────────┘
```

### Module Breakdown

```
ktb/
├── config/
│   ├── settings.py          # All configurable parameters
│   ├── pairs.py             # Pair-specific configurations
│   └── secrets.py           # API keys (gitignored)
│
├── data/
│   ├── feed.py              # WebSocket + REST data ingestion
│   ├── candles.py           # OHLCV candle management
│   └── indicators.py        # Technical indicator calculations
│
├── regime/
│   ├── detector.py          # Regime scoring engine
│   ├── transitions.py       # Transition rules and state machine
│   └── confidence.py        # Hysteresis and confirmation logic
│
├── strategies/
│   ├── base.py              # Abstract strategy interface
│   ├── grid.py              # Spot grid bot implementation
│   ├── momentum.py          # Perpetual momentum bot
│   └── funding_arb.py       # Funding rate arbitrage
│
├── execution/
│   ├── order_manager.py     # Order placement, modification, cancellation
│   ├── position_manager.py  # Position tracking, Layer 1/2/3 management
│   └── exchange.py          # Binance-specific API wrapper via ccxt
│
├── risk/
│   ├── manager.py           # Risk rules enforcement
│   ├── sizing.py            # Position sizing calculations
│   └── circuit_breaker.py   # Emergency stop logic
│
├── storage/
│   ├── database.py          # SQLite/PostgreSQL interface
│   ├── models.py            # Data models (trades, positions, regimes)
│   └── migrations.py        # Schema versioning
│
├── alerts/
│   ├── telegram.py          # Telegram bot notifications
│   └── logger.py            # Structured logging
│
├── backtest/
│   ├── engine.py            # Backtesting framework
│   ├── data_loader.py       # Historical data loading
│   └── report.py            # Performance reporting
│
├── main.py                  # Entry point and orchestration loop
└── cli.py                   # Command-line interface
```

### Main Loop (Pseudocode)

```python
async def main_loop():
    while True:
        # 1. Ingest latest data
        candles = await data_feed.get_latest()
        indicators = calculate_indicators(candles)

        # 2. Detect regime (every 4h candle close)
        if is_candle_close(timeframe='4h'):
            new_regime = regime_detector.score(indicators)
            if new_regime != current_regime:
                await transition_manager.execute(
                    from_regime=current_regime,
                    to_regime=new_regime,
                    positions=position_manager.get_all()
                )
                current_regime = new_regime

        # 3. Run active strategy
        active_strategy = strategy_manager.get_active(current_regime)
        orders = active_strategy.generate_orders(candles, indicators)

        # 4. Risk check before execution
        approved_orders = risk_manager.validate(orders, portfolio_state)

        # 5. Execute approved orders
        await order_executor.submit(approved_orders)

        # 6. Manage legacy positions (Layer 1)
        await position_manager.manage_legacy()

        # 7. Run background strategies (funding arb)
        await funding_arb.check_and_execute()

        # 8. Risk monitoring
        await risk_manager.check_circuit_breakers(portfolio_state)

        # 9. Alerts and logging
        await alerts.send_status_update()

        # Sleep until next tick
        await asyncio.sleep(interval)
```

---

## 10. Realistic Expectations

### Return Projections (Conservative)

| Scenario | Monthly | Annual | On $3K |
|---|---|---|---|
| Best months (ranging + good trends) | 5-10% | — | $150-300/mo |
| Average months | 2-5% | ~30-60% | $60-150/mo |
| Bad months (trend against grids, whipsaw) | -5% to -15% | — | -$150 to -$450 |
| **Blended realistic annual** | — | **20-40%** | **$600-1,200/yr** |

### What These Numbers Mean

- A 20-40% annual return is genuinely good (hedge funds target 15-25%)
- On $3K, this translates to $600-1,200/year in absolute terms
- Compounding: $3K at 30%/yr = $3,900 Y1 → $5,070 Y2 → $6,591 Y3 → $8,568 Y4 → $11,139 Y5
- The bot's value increases as capital grows — same edge, bigger positions
- Months of drawdown are normal and expected — don't panic-adjust during drawdowns

### What Will NOT Happen

- Guaranteed profits every month
- 100%+ annual returns without extreme risk
- Zero drawdown periods
- Set-and-forget operation (monitoring required)

### Compounding Trajectory

```
Year 0: $3,000
Year 1: $3,900  (30% return)
Year 2: $5,070
Year 3: $6,591
Year 4: $8,568
Year 5: $11,139

With additional deposits of $500/month:
Year 1: $3,900 + $6,000 deposits = $9,900
Year 2: $9,900 × 1.3 = $12,870 + $6,000 = $18,870
Year 3: $18,870 × 1.3 = $24,531 + $6,000 = $30,531
Year 4: $30,531 × 1.3 = $39,690 + $6,000 = $45,690
Year 5: $45,690 × 1.3 = $59,397

$3K → $59K in 5 years with consistent deposits + compounding
```

---

## 11. Implementation Roadmap

### Phase 1: Foundation (Build & Backtest)

- [ ] Project setup (Python, dependencies, config)
- [ ] Data engine (Binance WebSocket + REST, OHLCV caching)
- [ ] Indicator calculations (EMA, ADX, RSI, ATR, Bollinger Bands)
- [ ] Regime detection engine with scoring and hysteresis
- [ ] Backtesting framework with historical data
- [ ] Grid bot strategy implementation
- [ ] Momentum bot strategy implementation
- [ ] Funding arb strategy implementation
- [ ] Backtest all strategies individually (minimum 6 months data)
- [ ] Backtest regime-aware switching with transition costs

### Phase 2: Risk & Execution

- [ ] Position manager (Layer 1/2/3 architecture)
- [ ] Transition manager (all 6 transition scenarios)
- [ ] Risk manager (stop-losses, circuit breakers, position sizing)
- [ ] Order executor (Binance API via ccxt)
- [ ] Database (trade logging, position tracking, regime history)
- [ ] Error handling and recovery (API failures, disconnects)

### Phase 3: Paper Trading

- [ ] Deploy on Binance Spot Testnet + Futures Testnet
- [ ] Run for minimum 14 days
- [ ] Validate regime detection accuracy
- [ ] Validate transition behavior
- [ ] Validate risk management triggers
- [ ] Compare paper results to backtest expectations

### Phase 4: Live Deployment (Small Capital)

- [ ] Deploy with $500 (not full $3K)
- [ ] Monitor for 14 days
- [ ] Validate order execution, fills, fees match expectations
- [ ] Telegram alerts working correctly
- [ ] Scale to full $3,000 allocation

### Phase 5: Optimization & Scaling

- [ ] Analyze first 30 days of live performance
- [ ] Tune regime detection thresholds
- [ ] Optimize grid spacing and momentum parameters
- [ ] Add ETH/USDT grid when capital > $10K
- [ ] Move deployment to VPS for 24/7 uptime
- [ ] Add performance dashboard

---

## Appendix A: Key Terminology

| Term | Definition |
|---|---|
| **Grid Level** | A specific price point where a buy or sell order is placed |
| **Grid Spacing** | Percentage gap between adjacent grid levels |
| **Regime** | Current market state (ranging, trending up, trending down, high volatility) |
| **Hysteresis** | Dead zone between switch-from and switch-to thresholds to prevent oscillation |
| **Layer 1** | Legacy positions from previous regime, managed with tightened stops |
| **Layer 2** | Active strategy positions for current regime |
| **Layer 3** | Always-on components (funding arb, risk monitor, regime detector) |
| **QFZP** | Qualifying Free Zone Person — UAE tax status for 0% corporate tax |
| **Funding Rate** | Fee exchanged between longs and shorts on perpetual futures every 8h |
| **Delta-Neutral** | Position with no directional exposure (spot long + perp short) |
| **ATR** | Average True Range — volatility indicator |
| **ADX** | Average Directional Index — trend strength indicator (>25 = trending) |
| **EMA** | Exponential Moving Average — trend direction indicator |
| **Whipsaw** | Rapid false signals causing repeated losses in choppy markets |
| **Switching Cost** | Losses incurred when closing positions to change strategies |

## Appendix B: Binance API Reference

| Endpoint | Use | Rate Limit |
|---|---|---|
| `GET /api/v3/klines` | Historical OHLCV candles | 2 weight |
| `POST /api/v3/order` | Place spot order | 1 weight |
| `DELETE /api/v3/order` | Cancel spot order | 1 weight |
| `GET /fapi/v1/klines` | Futures candles | 5 weight |
| `POST /fapi/v1/order` | Place futures order | 1 weight |
| `GET /fapi/v1/premiumIndex` | Funding rate | 1 weight |
| `wss://stream.binance.com` | Real-time WebSocket | N/A |
| Total limit | | 1200 weight/min |

## Appendix C: Risk Scenarios & Responses

| Scenario | Probability | Impact | Response |
|---|---|---|---|
| BTC flash crash (-20% in 1h) | Low | High | Grid stop-loss triggers, momentum short profits, circuit breaker pauses |
| Exchange outage (Binance down) | Low | Medium | Existing stop-losses on exchange survive, bot reconnects on recovery |
| API key compromised | Very Low | Critical | Withdrawal whitelist enabled, IP restriction on API key, immediate key rotation |
| Regime misdetection | Medium | Low-Medium | Hysteresis prevents whipsaw, Layer 1 manages legacy positions |
| Prolonged bear market (3+ months) | Medium | High | Grid paused, momentum catches downtrend, DCA optional with reserve |
| Funding rate negative for weeks | Medium | Low | Auto-exit funding arb, minimal capital at risk ($200) |
