"""Strategy API routes."""

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter(prefix="/strategies", tags=["strategies"])


class StrategyConfig(BaseModel):
    name: str
    description: str
    params: dict


class VersionResponse(BaseModel):
    name: str
    description: str
    capital: dict
    regime: dict
    grid: dict
    momentum: dict
    funding_arb: dict


@router.get("", response_model=list[StrategyConfig])
async def list_strategies():
    """List available strategies and their config schemas."""
    return [
        StrategyConfig(
            name="grid",
            description="Spot grid bot — places buy/sell grid from center with ATR-dynamic range",
            params={
                "capital": {"type": "float", "default": 1200.0, "description": "Capital allocation"},
                "grid_range_pct": {"type": "float", "default": 0.10, "description": "Grid range (±%)"},
                "num_levels": {"type": "int", "default": 35, "description": "Number of grid levels"},
                "recalibrate_hours": {"type": "int", "default": 24, "description": "Recalibration interval"},
                "recalibrate_shift_pct": {"type": "float", "default": 0.08, "description": "Price shift for recalibration"},
                "stop_loss_pct": {"type": "float", "default": 0.08, "description": "Stop loss below grid"},
                "atr_range_mult": {"type": "float", "default": 6.0, "description": "ATR multiplier for dynamic range"},
            },
        ),
        StrategyConfig(
            name="momentum",
            description="Perpetual futures momentum — EMA crossover with trailing stops",
            params={
                "capital": {"type": "float", "default": 1200.0, "description": "Capital allocation"},
                "max_leverage": {"type": "int", "default": 3, "description": "Maximum leverage"},
                "risk_per_trade_pct": {"type": "float", "default": 0.02, "description": "Risk per trade (%)"},
                "stop_atr_mult": {"type": "float", "default": 1.5, "description": "Stop loss ATR multiplier"},
                "trail_atr_mult": {"type": "float", "default": 2.0, "description": "Trailing stop ATR multiplier"},
                "rsi_lower": {"type": "int", "default": 25, "description": "RSI lower bound"},
                "rsi_upper": {"type": "int", "default": 75, "description": "RSI upper bound"},
                "volume_mult": {"type": "float", "default": 0.8, "description": "Volume SMA multiplier"},
            },
        ),
        StrategyConfig(
            name="funding_arb",
            description="Delta-neutral funding rate arbitrage — always-on",
            params={
                "capital": {"type": "float", "default": 300.0, "description": "Capital allocation"},
                "entry_rate_threshold": {"type": "float", "default": 0.00005, "description": "Min rate to enter (0.005%)"},
                "exit_rate_threshold": {"type": "float", "default": 0.0, "description": "Rate threshold for exit"},
                "exit_consecutive_periods": {"type": "int", "default": 3, "description": "Consecutive periods below exit threshold"},
            },
        ),
    ]


@router.get("/versions", response_model=list[VersionResponse])
async def get_versions():
    """List available strategy versions with all parameters."""
    from ktb.config.versions import list_versions

    versions = list_versions()
    return [
        VersionResponse(
            name=v.name,
            description=v.description,
            capital={
                "initial": v.capital.initial,
                "grid": v.capital.grid,
                "momentum": v.capital.momentum,
                "arb": v.capital.arb,
            },
            regime={
                "switch_to_threshold": v.regime.switch_to_threshold,
                "stay_threshold": v.regime.stay_threshold,
                "confirm_candles": v.regime.confirm_candles,
                "min_hold_bars": v.regime.min_hold_bars,
                "score_smooth_window": v.regime.score_smooth_window,
            },
            grid={
                "grid_range_pct": v.grid.grid_range_pct,
                "num_levels": v.grid.num_levels,
                "recalibrate_hours": v.grid.recalibrate_hours,
                "recalibrate_shift_pct": v.grid.recalibrate_shift_pct,
                "stop_loss_pct": v.grid.stop_loss_pct,
                "min_range_pct": v.grid.min_range_pct,
                "max_range_pct": v.grid.max_range_pct,
                "atr_range_mult": v.grid.atr_range_mult,
            },
            momentum={
                "max_leverage": v.momentum.max_leverage,
                "risk_per_trade_pct": v.momentum.risk_per_trade_pct,
                "stop_atr_mult": v.momentum.stop_atr_mult,
                "trail_atr_mult": v.momentum.trail_atr_mult,
                "trail_activate_atr": v.momentum.trail_activate_atr,
                "rsi_lower": v.momentum.rsi_lower,
                "rsi_upper": v.momentum.rsi_upper,
                "volume_mult": v.momentum.volume_mult,
                "continuation_adx": v.momentum.continuation_adx,
                "continuation_ema_sep": v.momentum.continuation_ema_sep,
            },
            funding_arb={
                "entry_rate_threshold": v.funding_arb.entry_rate_threshold,
                "exit_rate_threshold": v.funding_arb.exit_rate_threshold,
                "exit_consecutive_periods": v.funding_arb.exit_consecutive_periods,
            },
        )
        for v in versions
    ]
