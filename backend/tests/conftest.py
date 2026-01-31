"""Shared test fixtures."""

import pytest


@pytest.fixture
def sample_settings():
    """Return settings with test overrides."""
    from ktb.config.settings import Settings

    return Settings(
        database_url="postgresql+asyncpg://localhost:5432/ktb",
        redis_url="redis://localhost:6379/0",
        binance_testnet=True,
        log_level="DEBUG",
    )
