"""Application settings via Pydantic."""

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="KTB_",
        case_sensitive=False,
    )

    # Database
    database_url: str = Field(
        default="postgresql+asyncpg://localhost:5432/ktb",
        description="Async PostgreSQL connection string",
    )

    # Redis
    redis_url: str = Field(
        default="redis://localhost:6379/0",
        description="Redis connection string",
    )

    # Exchange
    binance_api_key: str = Field(default="", description="Binance API key")
    binance_api_secret: str = Field(default="", description="Binance API secret")
    binance_testnet: bool = Field(default=True, description="Use Binance testnet")

    # Trading
    initial_capital: float = Field(default=3000.0, description="Initial capital in USDT")
    grid_allocation_pct: float = Field(default=0.73, description="Grid strategy allocation %")
    momentum_allocation_pct: float = Field(default=0.13, description="Momentum strategy allocation %")
    arb_allocation_pct: float = Field(default=0.07, description="Funding arb allocation %")
    reserve_pct: float = Field(default=0.07, description="Cash reserve %")

    # Risk
    max_leverage: int = Field(default=3, description="Maximum leverage on any position")
    risk_per_trade_pct: float = Field(default=0.02, description="Max risk per trade as fraction")
    circuit_breaker_24h_pct: float = Field(default=-0.05, description="24h drawdown circuit breaker")
    circuit_breaker_7d_pct: float = Field(default=-0.10, description="7d drawdown circuit breaker")
    circuit_breaker_peak_pct: float = Field(default=-0.15, description="Peak drawdown full stop")

    # API
    api_host: str = Field(default="0.0.0.0", description="API host")
    api_port: int = Field(default=8000, description="API port")
    cors_origins: list[str] = Field(
        default=["http://localhost:3000"],
        description="Allowed CORS origins",
    )

    # Logging
    log_level: str = Field(default="INFO", description="Log level")
    log_json: bool = Field(default=False, description="JSON structured logging")


settings = Settings()
