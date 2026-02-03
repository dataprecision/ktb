"""Tests for configuration and settings."""

import pytest

from ktb.config.settings import Settings


def test_default_settings():
    """Default settings load without errors."""
    s = Settings(
        database_url="postgresql+asyncpg://localhost:5432/ktb",
        redis_url="redis://localhost:6379/0",
    )
    assert s.database_url == "postgresql+asyncpg://localhost:5432/ktb"
    assert s.redis_url == "redis://localhost:6379/0"
    assert s.binance_testnet is True
    assert s.initial_capital == 3000.0
    assert s.max_leverage == 3


def test_allocation_percentages():
    """Capital allocation sums to 100%."""
    s = Settings()
    total = (
        s.grid_allocation_pct
        + s.momentum_allocation_pct
        + s.arb_allocation_pct
        + s.reserve_pct
    )
    assert abs(total - 1.0) < 1e-9


def test_risk_parameters():
    """Risk parameters are within safe bounds."""
    s = Settings()
    assert s.max_leverage <= 5
    assert s.risk_per_trade_pct <= 0.05
    assert s.circuit_breaker_24h_pct < 0
    assert s.circuit_breaker_7d_pct < 0
    assert s.circuit_breaker_peak_pct < 0
    assert s.circuit_breaker_peak_pct < s.circuit_breaker_7d_pct


def test_env_override():
    """Settings can be overridden via constructor (simulates env vars)."""
    s = Settings(
        initial_capital=5000.0,
        max_leverage=2,
        log_level="DEBUG",
    )
    assert s.initial_capital == 5000.0
    assert s.max_leverage == 2
    assert s.log_level == "DEBUG"


def test_cors_origins():
    """CORS origins include localhost:3000 for Next.js dev server."""
    s = Settings()
    assert "http://localhost:3000" in s.cors_origins
