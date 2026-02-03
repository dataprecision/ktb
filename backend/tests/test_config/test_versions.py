"""Tests for strategy versioning system."""

import pytest

from ktb.config.versions import (
    ArbConfig,
    CapitalConfig,
    GridConfig,
    MomentumConfig,
    RegimeConfig,
    StrategyVersion,
    get_default_version,
    list_versions,
    load_version,
)


class TestLoadVersion:
    def test_load_v1(self):
        v = load_version("v1")
        assert v.name == "v1"
        assert v.capital.grid == 2200.0
        assert v.capital.momentum == 400.0
        assert v.capital.arb == 200.0
        assert v.regime.switch_to_threshold == 65
        assert v.regime.confirm_candles == 2
        assert v.grid.stop_loss_pct == 0.15
        assert v.momentum.rsi_lower == 30
        assert v.momentum.rsi_upper == 70
        assert v.momentum.volume_mult == 1.0
        assert v.funding_arb.entry_rate_threshold == 0.0001

    def test_load_v2(self):
        v = load_version("v2")
        assert v.name == "v2"
        assert v.capital.grid == 1200.0
        assert v.capital.momentum == 1200.0
        assert v.capital.arb == 300.0
        assert v.regime.switch_to_threshold == 75
        assert v.regime.min_hold_bars == 18
        assert v.grid.atr_range_mult == 6.0
        assert v.grid.stop_loss_pct == 0.08
        assert v.momentum.rsi_lower == 25
        assert v.momentum.rsi_upper == 75
        assert v.momentum.volume_mult == 0.8
        assert v.funding_arb.entry_rate_threshold == 0.00005

    def test_load_nonexistent_raises(self):
        with pytest.raises(FileNotFoundError, match="not found"):
            load_version("v999")

    def test_v1_vs_v2_differences(self):
        """Key differences between v1 and v2 are preserved."""
        v1 = load_version("v1")
        v2 = load_version("v2")

        # Capital rebalanced
        assert v1.capital.grid > v2.capital.grid
        assert v1.capital.momentum < v2.capital.momentum

        # Regime anti-whipsaw
        assert v2.regime.switch_to_threshold > v1.regime.switch_to_threshold
        assert v2.regime.min_hold_bars > v1.regime.min_hold_bars

        # Grid tighter stop
        assert v2.grid.stop_loss_pct < v1.grid.stop_loss_pct

        # Momentum relaxed filters
        assert v2.momentum.rsi_lower < v1.momentum.rsi_lower
        assert v2.momentum.rsi_upper > v1.momentum.rsi_upper
        assert v2.momentum.volume_mult < v1.momentum.volume_mult

        # Arb lower threshold
        assert v2.funding_arb.entry_rate_threshold < v1.funding_arb.entry_rate_threshold


class TestListVersions:
    def test_returns_both_versions(self):
        versions = list_versions()
        names = [v.name for v in versions]
        assert "v1" in names
        assert "v2" in names
        assert len(versions) >= 2

    def test_versions_sorted(self):
        versions = list_versions()
        names = [v.name for v in versions]
        assert names == sorted(names)


class TestGetDefaultVersion:
    def test_returns_v2(self):
        v = get_default_version()
        assert v.name == "v2"
        assert v.capital.grid == 1200.0


class TestStrategyVersionToDict:
    def test_serialization(self):
        v = load_version("v2")
        d = v.to_dict()
        assert d["name"] == "v2"
        assert d["capital"]["grid"] == 1200.0
        assert d["regime"]["switch_to_threshold"] == 75
        assert d["grid"]["atr_range_mult"] == 6.0
        assert d["momentum"]["rsi_lower"] == 25
        assert d["funding_arb"]["entry_rate_threshold"] == 0.00005


class TestDataclassDefaults:
    def test_capital_defaults(self):
        c = CapitalConfig()
        assert c.initial == 3000.0
        assert c.grid == 1200.0

    def test_regime_defaults(self):
        r = RegimeConfig()
        assert r.switch_to_threshold == 75
        assert r.min_hold_bars == 18

    def test_momentum_defaults_match_v2(self):
        m = MomentumConfig()
        assert m.rsi_lower == 25
        assert m.volume_mult == 0.8
        assert m.continuation_adx == 30
