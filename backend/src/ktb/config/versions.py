"""Strategy version definitions and loader.

Named parameter sets for backtesting different strategy configurations.
YAML files in config/versions/ define each version; this module loads them.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path

import yaml


VERSIONS_DIR = Path(__file__).parent / "versions"


@dataclass
class CapitalConfig:
    initial: float = 3000.0
    grid: float = 1200.0
    momentum: float = 1200.0
    arb: float = 300.0


@dataclass
class RegimeConfig:
    switch_to_threshold: int = 75
    stay_threshold: int = 35
    confirm_candles: int = 3
    min_hold_bars: int = 18
    score_smooth_window: int = 6


@dataclass
class GridConfig:
    grid_range_pct: float = 0.10
    num_levels: int = 35
    recalibrate_hours: int = 24
    recalibrate_shift_pct: float = 0.08
    stop_loss_pct: float = 0.08
    min_range_pct: float = 0.04
    max_range_pct: float = 0.12
    atr_range_mult: float = 6.0


@dataclass
class MomentumConfig:
    max_leverage: int = 3
    risk_per_trade_pct: float = 0.02
    stop_atr_mult: float = 1.5
    trail_atr_mult: float = 2.0
    trail_activate_atr: float = 1.0
    rsi_lower: int = 25
    rsi_upper: int = 75
    volume_mult: float = 0.8
    continuation_adx: int = 30
    continuation_ema_sep: float = 0.003


@dataclass
class ArbConfig:
    entry_rate_threshold: float = 0.00005
    exit_rate_threshold: float = 0.0
    exit_consecutive_periods: int = 3


@dataclass
class StrategyVersion:
    name: str = "v2"
    description: str = ""
    capital: CapitalConfig = field(default_factory=CapitalConfig)
    regime: RegimeConfig = field(default_factory=RegimeConfig)
    grid: GridConfig = field(default_factory=GridConfig)
    momentum: MomentumConfig = field(default_factory=MomentumConfig)
    funding_arb: ArbConfig = field(default_factory=ArbConfig)

    def to_dict(self) -> dict:
        """Serialize to dict for JSON storage."""
        return asdict(self)


def load_version(name: str) -> StrategyVersion:
    """Load a strategy version from YAML.

    Args:
        name: Version name (e.g. "v1", "v2"). Looks for {name}.yaml in versions dir.

    Returns:
        StrategyVersion populated from the YAML file.

    Raises:
        FileNotFoundError: If the version YAML doesn't exist.
        ValueError: If the YAML is malformed.
    """
    path = VERSIONS_DIR / f"{name}.yaml"
    if not path.exists():
        raise FileNotFoundError(f"Version '{name}' not found at {path}")

    with open(path) as f:
        data = yaml.safe_load(f)

    if not isinstance(data, dict):
        raise ValueError(f"Invalid version file: {path}")

    return _parse_version(data)


def list_versions() -> list[StrategyVersion]:
    """Scan the versions directory and return all defined versions."""
    versions = []
    if not VERSIONS_DIR.exists():
        return versions

    for path in sorted(VERSIONS_DIR.glob("*.yaml")):
        with open(path) as f:
            data = yaml.safe_load(f)
        if isinstance(data, dict):
            versions.append(_parse_version(data))

    return versions


def get_default_version() -> StrategyVersion:
    """Return the default version (v2 — current best params).

    Tries to load from YAML first; falls back to hardcoded defaults.
    """
    try:
        return load_version("v2")
    except (FileNotFoundError, ValueError):
        return StrategyVersion()


def _parse_version(data: dict) -> StrategyVersion:
    """Parse a YAML dict into a StrategyVersion."""
    capital_data = data.get("capital", {})
    regime_data = data.get("regime", {})
    grid_data = data.get("grid", {})
    momentum_data = data.get("momentum", {})
    arb_data = data.get("funding_arb", {})

    return StrategyVersion(
        name=data.get("name", "unknown"),
        description=data.get("description", ""),
        capital=CapitalConfig(**capital_data) if capital_data else CapitalConfig(),
        regime=RegimeConfig(**regime_data) if regime_data else RegimeConfig(),
        grid=GridConfig(**grid_data) if grid_data else GridConfig(),
        momentum=MomentumConfig(**momentum_data) if momentum_data else MomentumConfig(),
        funding_arb=ArbConfig(**arb_data) if arb_data else ArbConfig(),
    )
