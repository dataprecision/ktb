"""Strategy API routes."""

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter(prefix="/strategies", tags=["strategies"])


class StrategyConfig(BaseModel):
    name: str
    description: str
    params: dict


@router.get("", response_model=list[StrategyConfig])
async def list_strategies():
    """List available strategies and their config schemas."""
    return [
        StrategyConfig(
            name="grid",
            description="Spot grid bot — places buy/sell grid ±10% from center",
            params={
                "capital": {"type": "float", "default": 2200.0, "description": "Capital allocation"},
                "grid_range_pct": {"type": "float", "default": 0.10, "description": "Grid range (±%)"},
                "num_levels": {"type": "int", "default": 35, "description": "Number of grid levels"},
                "recalibrate_hours": {"type": "int", "default": 24, "description": "Recalibration interval"},
                "recalibrate_shift_pct": {"type": "float", "default": 0.05, "description": "Price shift for recalibration"},
                "stop_loss_pct": {"type": "float", "default": 0.15, "description": "Stop loss below grid"},
            },
        ),
        StrategyConfig(
            name="momentum",
            description="Perpetual futures momentum — EMA crossover with trailing stops",
            params={
                "capital": {"type": "float", "default": 400.0, "description": "Capital allocation"},
                "max_leverage": {"type": "int", "default": 3, "description": "Maximum leverage"},
                "risk_per_trade_pct": {"type": "float", "default": 0.02, "description": "Risk per trade (%)"},
                "stop_atr_mult": {"type": "float", "default": 1.5, "description": "Stop loss ATR multiplier"},
                "trail_atr_mult": {"type": "float", "default": 2.0, "description": "Trailing stop ATR multiplier"},
            },
        ),
        StrategyConfig(
            name="funding_arb",
            description="Delta-neutral funding rate arbitrage — always-on",
            params={
                "capital": {"type": "float", "default": 200.0, "description": "Capital allocation"},
                "entry_rate_threshold": {"type": "float", "default": 0.0001, "description": "Min rate to enter (0.01%)"},
                "exit_rate_threshold": {"type": "float", "default": 0.0, "description": "Rate threshold for exit"},
                "exit_consecutive_periods": {"type": "int", "default": 3, "description": "Consecutive periods below exit threshold"},
            },
        ),
    ]
