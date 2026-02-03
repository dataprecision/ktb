"""Quarter-level classifier: find indicator patterns that predict grid profitability.

Uses sweep ground truth (which quarters were profitable) + pre-computed indicators
to find the combination of technical indicator thresholds that best separates
profitable from unprofitable quarters. No backtesting needed — pure data analysis.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import combinations

import numpy as np

from ktb.indicators.engine import IndicatorResult


@dataclass
class QuarterProfile:
    """Indicator summary statistics for one quarter."""

    period_label: str
    profitable: bool
    best_return_pct: float

    # Indicator means over the quarter
    mean_adx: float
    mean_rsi: float
    mean_bb_width: float
    mean_atr_pct: float          # ATR / close price
    mean_plus_di: float
    mean_minus_di: float
    mean_di_spread: float        # plus_di - minus_di
    mean_ema_spread_pct: float   # (ema9 - ema21) / ema21
    mean_ema200_dist_pct: float  # (close - ema200) / ema200
    mean_volume_ratio: float     # sma_volume_20[i] / sma_volume_20[i-20]

    # Indicator percentiles / distribution
    pct_adx_below_20: float      # % of bars where ADX < 20
    pct_adx_below_25: float
    pct_rsi_40_60: float         # % of bars where RSI in [40,60] (ranging)
    pct_bb_width_below_avg: float
    pct_price_above_ema200: float


@dataclass
class ClassifierRule:
    """A single indicator threshold rule."""

    indicator: str
    operator: str   # "<" or ">"
    threshold: float
    accuracy: float
    tp: int  # True positives (predicted profitable + was profitable)
    fp: int
    fn: int
    tn: int


@dataclass
class ClassifierResult:
    """Result of the quarter classification analysis."""

    # Per-quarter profiles
    quarters: list[QuarterProfile] = field(default_factory=list)

    # Single-indicator rules ranked by accuracy
    single_rules: list[ClassifierRule] = field(default_factory=list)

    # Best multi-indicator rule
    best_combo_rules: list[ClassifierRule] = field(default_factory=list)
    best_combo_accuracy: float = 0.0
    best_combo_tp: int = 0
    best_combo_fp: int = 0
    best_combo_fn: int = 0
    best_combo_tn: int = 0


class QuarterClassifier:
    """Analyze indicator patterns across profitable vs unprofitable quarters."""

    def __init__(
        self,
        timestamps: np.ndarray,
        closes: np.ndarray,
        indicators: IndicatorResult,
    ):
        self.timestamps = timestamps
        self.closes = closes
        self.indicators = indicators
        self.n_bars = len(timestamps)

    def profile_quarters(
        self,
        quarter_info: list[dict],
    ) -> list[QuarterProfile]:
        """Compute indicator summary stats for each quarter.

        Args:
            quarter_info: List of dicts with:
                - period_label: str
                - start_idx: int
                - end_idx: int
                - best_return_pct: float (from sweep)
        """
        profiles: list[QuarterProfile] = []

        for q in quarter_info:
            label = q["period_label"]
            si = q["start_idx"]
            ei = q["end_idx"]
            best_ret = q["best_return_pct"]

            ind = self.indicators
            closes_q = self.closes[si:ei]

            # Extract indicator slices
            adx = ind.adx[si:ei]
            rsi = ind.rsi[si:ei]
            bb_width = ind.bb_width[si:ei]
            atr = ind.atr[si:ei]
            plus_di = ind.plus_di[si:ei]
            minus_di = ind.minus_di[si:ei]
            ema9 = ind.ema_9[si:ei]
            ema21 = ind.ema_21[si:ei]
            ema200 = ind.ema_200[si:ei]
            vol_sma = ind.sma_volume_20[si:ei]

            n = ei - si

            # Means (ignoring NaN)
            mean_adx = _nanmean(adx)
            mean_rsi = _nanmean(rsi)
            mean_bb_width = _nanmean(bb_width)

            # ATR as % of price
            valid = ~np.isnan(atr) & (closes_q > 0)
            mean_atr_pct = float(np.mean(atr[valid] / closes_q[valid])) if np.any(valid) else 0.0

            mean_plus_di = _nanmean(plus_di)
            mean_minus_di = _nanmean(minus_di)

            # DI spread
            di_valid = ~np.isnan(plus_di) & ~np.isnan(minus_di)
            mean_di_spread = float(np.mean(plus_di[di_valid] - minus_di[di_valid])) if np.any(di_valid) else 0.0

            # EMA spread %
            ema_valid = ~np.isnan(ema9) & ~np.isnan(ema21) & (ema21 > 0)
            mean_ema_spread = float(np.mean((ema9[ema_valid] - ema21[ema_valid]) / ema21[ema_valid])) if np.any(ema_valid) else 0.0

            # Distance from EMA200
            e200_valid = ~np.isnan(ema200) & (ema200 > 0) & (closes_q > 0)
            mean_ema200_dist = float(np.mean((closes_q[e200_valid] - ema200[e200_valid]) / ema200[e200_valid])) if np.any(e200_valid) else 0.0

            # Volume trend ratio
            vol_valid = ~np.isnan(vol_sma)
            if np.sum(vol_valid) > 20:
                v = vol_sma[vol_valid]
                mean_vol_ratio = float(np.mean(v[-len(v)//2:]) / np.mean(v[:len(v)//2])) if np.mean(v[:len(v)//2]) > 0 else 1.0
            else:
                mean_vol_ratio = 1.0

            # Percentile metrics
            adx_valid = adx[~np.isnan(adx)]
            n_adx = len(adx_valid)
            pct_adx_below_20 = float(np.sum(adx_valid < 20) / n_adx) if n_adx > 0 else 0.0
            pct_adx_below_25 = float(np.sum(adx_valid < 25) / n_adx) if n_adx > 0 else 0.0

            rsi_valid = rsi[~np.isnan(rsi)]
            n_rsi = len(rsi_valid)
            pct_rsi_40_60 = float(np.sum((rsi_valid >= 40) & (rsi_valid <= 60)) / n_rsi) if n_rsi > 0 else 0.0

            bb_valid = bb_width[~np.isnan(bb_width)]
            if len(bb_valid) > 20:
                bb_avg = np.mean(bb_valid)
                pct_bb_below_avg = float(np.sum(bb_valid < bb_avg) / len(bb_valid))
            else:
                pct_bb_below_avg = 0.5

            pct_above_200 = float(np.sum(closes_q[e200_valid] > ema200[e200_valid]) / np.sum(e200_valid)) if np.any(e200_valid) else 0.5

            profiles.append(QuarterProfile(
                period_label=label,
                profitable=best_ret > 0,
                best_return_pct=best_ret,
                mean_adx=round(mean_adx, 2),
                mean_rsi=round(mean_rsi, 2),
                mean_bb_width=round(mean_bb_width, 6),
                mean_atr_pct=round(mean_atr_pct, 6),
                mean_plus_di=round(mean_plus_di, 2),
                mean_minus_di=round(mean_minus_di, 2),
                mean_di_spread=round(mean_di_spread, 2),
                mean_ema_spread_pct=round(mean_ema_spread, 6),
                mean_ema200_dist_pct=round(mean_ema200_dist, 6),
                mean_volume_ratio=round(mean_vol_ratio, 4),
                pct_adx_below_20=round(pct_adx_below_20, 4),
                pct_adx_below_25=round(pct_adx_below_25, 4),
                pct_rsi_40_60=round(pct_rsi_40_60, 4),
                pct_bb_width_below_avg=round(pct_bb_below_avg, 4),
                pct_price_above_ema200=round(pct_above_200, 4),
            ))

        return profiles

    def find_best_rules(
        self,
        profiles: list[QuarterProfile],
    ) -> ClassifierResult:
        """Find indicator thresholds that best separate profitable from unprofitable.

        Tests every indicator with multiple threshold candidates. For each,
        computes accuracy on the 21 quarters. Then finds the best 2-3 rule combo.
        """
        result = ClassifierResult(quarters=profiles)

        # All numeric indicator fields we can test
        indicator_fields = [
            ("mean_adx", "<"),           # Lower ADX → ranging → profitable?
            ("mean_adx", ">"),           # Or higher?
            ("mean_rsi", ">"),           # RSI above 50 → bullish → profitable?
            ("mean_bb_width", "<"),       # Tighter bands → ranging
            ("mean_atr_pct", "<"),        # Lower volatility
            ("mean_plus_di", ">"),        # Bullish directional
            ("mean_minus_di", "<"),       # Less bearish
            ("mean_di_spread", ">"),      # DI+ > DI- (bullish)
            ("mean_ema_spread_pct", ">"), # EMA9 > EMA21 (bullish)
            ("mean_ema200_dist_pct", ">"),# Price above EMA200
            ("mean_volume_ratio", "<"),   # Declining volume
            ("mean_volume_ratio", ">"),   # Rising volume
            ("pct_adx_below_20", ">"),    # More time with low ADX
            ("pct_adx_below_25", ">"),    # More time with moderate ADX
            ("pct_rsi_40_60", ">"),       # More time in neutral RSI
            ("pct_bb_width_below_avg", ">"),  # Tighter than average
            ("pct_price_above_ema200", ">"),  # More time above 200 EMA
        ]

        profitable = [p for p in profiles if p.profitable]
        unprofitable = [p for p in profiles if not p.profitable]

        all_single_rules: list[ClassifierRule] = []

        for field_name, op in indicator_fields:
            on_vals = [getattr(p, field_name) for p in profitable]
            off_vals = [getattr(p, field_name) for p in unprofitable]

            if not on_vals or not off_vals:
                continue

            # Try multiple thresholds: mean, median, and several percentile points
            all_vals = sorted(on_vals + off_vals)
            thresholds = set()
            thresholds.add(float(np.mean(on_vals)))
            thresholds.add(float(np.mean(off_vals)))
            thresholds.add((float(np.mean(on_vals)) + float(np.mean(off_vals))) / 2)
            # Try every midpoint between consecutive sorted values
            for i in range(len(all_vals) - 1):
                thresholds.add((all_vals[i] + all_vals[i + 1]) / 2)

            for thresh in thresholds:
                tp, fp, fn, tn = self._evaluate_rule(profiles, field_name, op, thresh)
                total = tp + fp + fn + tn
                acc = (tp + tn) / total if total > 0 else 0.0

                all_single_rules.append(ClassifierRule(
                    indicator=field_name,
                    operator=op,
                    threshold=round(thresh, 6),
                    accuracy=round(acc, 4),
                    tp=tp, fp=fp, fn=fn, tn=tn,
                ))

        # Sort by accuracy, then by fewer false positives (FP is costly)
        all_single_rules.sort(key=lambda r: (r.accuracy, -r.fp), reverse=True)
        result.single_rules = all_single_rules[:30]  # Top 30

        # Try combinations of top single rules (different indicators only)
        self._find_best_combo(profiles, result)

        return result

    def _evaluate_rule(
        self,
        profiles: list[QuarterProfile],
        field_name: str,
        op: str,
        threshold: float,
    ) -> tuple[int, int, int, int]:
        """Evaluate a single rule. Returns (TP, FP, FN, TN)."""
        tp = fp = fn = tn = 0
        for p in profiles:
            val = getattr(p, field_name)
            if op == "<":
                predicts_on = val < threshold
            else:
                predicts_on = val > threshold

            if predicts_on and p.profitable:
                tp += 1
            elif predicts_on and not p.profitable:
                fp += 1
            elif not predicts_on and p.profitable:
                fn += 1
            else:
                tn += 1

        return tp, fp, fn, tn

    def _find_best_combo(
        self,
        profiles: list[QuarterProfile],
        result: ClassifierResult,
    ) -> None:
        """Find the best 2-3 rule combination from the top single rules.

        Uses only rules from different indicators to avoid redundancy.
        """
        # Get the best rule per indicator
        best_per_indicator: dict[str, ClassifierRule] = {}
        for rule in result.single_rules:
            key = f"{rule.indicator}_{rule.operator}"
            if key not in best_per_indicator:
                best_per_indicator[key] = rule

        candidates = list(best_per_indicator.values())[:10]  # Top 10 unique

        best_acc = 0.0
        best_combo: list[ClassifierRule] = []
        best_tp = best_fp = best_fn = best_tn = 0

        # Try all 2-rule and 3-rule combos
        for combo_size in [2, 3]:
            for combo in combinations(candidates, combo_size):
                # Skip if same indicator appears twice
                indicators = [r.indicator for r in combo]
                if len(set(indicators)) != len(indicators):
                    continue

                tp = fp = fn = tn = 0
                for p in profiles:
                    all_pass = True
                    for rule in combo:
                        val = getattr(p, rule.indicator)
                        if rule.operator == "<":
                            if val >= rule.threshold:
                                all_pass = False
                                break
                        else:
                            if val <= rule.threshold:
                                all_pass = False
                                break

                    if all_pass and p.profitable:
                        tp += 1
                    elif all_pass and not p.profitable:
                        fp += 1
                    elif not all_pass and p.profitable:
                        fn += 1
                    else:
                        tn += 1

                total = tp + fp + fn + tn
                acc = (tp + tn) / total if total > 0 else 0.0

                if acc > best_acc or (acc == best_acc and fp < best_fp):
                    best_acc = acc
                    best_combo = list(combo)
                    best_tp, best_fp, best_fn, best_tn = tp, fp, fn, tn

        result.best_combo_rules = best_combo
        result.best_combo_accuracy = round(best_acc, 4)
        result.best_combo_tp = best_tp
        result.best_combo_fp = best_fp
        result.best_combo_fn = best_fn
        result.best_combo_tn = best_tn


def _nanmean(arr: np.ndarray) -> float:
    """Mean ignoring NaN."""
    valid = arr[~np.isnan(arr)]
    return float(np.mean(valid)) if len(valid) > 0 else 0.0
