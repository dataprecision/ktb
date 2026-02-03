"""Regime detection types and models."""

from dataclasses import dataclass, field
from enum import Enum


class MarketRegime(str, Enum):
    """Market regime classification."""

    RANGING = "RANGING"
    TRENDING_UP = "TRENDING_UP"
    TRENDING_DOWN = "TRENDING_DOWN"


@dataclass
class RegimeScores:
    """Scores for each regime (0-100)."""

    ranging: float = 0.0
    trending_up: float = 0.0
    trending_down: float = 0.0
    high_volatility: bool = False

    @property
    def winner(self) -> MarketRegime:
        """Return the regime with the highest score."""
        scores = {
            MarketRegime.RANGING: self.ranging,
            MarketRegime.TRENDING_UP: self.trending_up,
            MarketRegime.TRENDING_DOWN: self.trending_down,
        }
        return max(scores, key=scores.get)  # type: ignore[arg-type]

    @property
    def winner_score(self) -> float:
        return max(self.ranging, self.trending_up, self.trending_down)


@dataclass
class RegimeState:
    """Current regime state with hysteresis tracking."""

    current: MarketRegime = MarketRegime.RANGING
    scores: RegimeScores = field(default_factory=RegimeScores)
    consecutive_confirms: int = 0
    pending_regime: MarketRegime | None = None
    # Score smoothing history (last 6 bars)
    score_history_ranging: list[float] = field(default_factory=list)
    score_history_up: list[float] = field(default_factory=list)
    score_history_down: list[float] = field(default_factory=list)
    # Minimum hold period counter
    bars_in_current_regime: int = 0
