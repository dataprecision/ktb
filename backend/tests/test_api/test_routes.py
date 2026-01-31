"""Tests for API routes."""

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from ktb.api.app import create_app
from ktb.api.deps import get_db
from ktb.config.settings import settings


@pytest.fixture
async def db_engine():
    engine = create_async_engine(settings.database_url, echo=False)
    yield engine
    await engine.dispose()


@pytest.fixture
async def db_session(db_engine):
    session_factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    async with session_factory() as session:
        yield session


@pytest.fixture
def app(db_engine):
    _app = create_app()
    session_factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)

    async def override_get_db():
        async with session_factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    _app.dependency_overrides[get_db] = override_get_db
    return _app


@pytest.fixture
async def client(app):
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


class TestHealthEndpoint:
    @pytest.mark.asyncio
    async def test_health(self, client):
        resp = await client.get("/api/health")
        assert resp.status_code == 200
        assert resp.json() == {"status": "ok"}


class TestStrategiesEndpoint:
    @pytest.mark.asyncio
    async def test_list_strategies(self, client):
        resp = await client.get("/api/strategies")
        assert resp.status_code == 200
        data = resp.json()
        assert len(data) == 3
        names = [s["name"] for s in data]
        assert "grid" in names
        assert "momentum" in names
        assert "funding_arb" in names


class TestBacktestsEndpoint:
    @pytest.mark.asyncio
    async def test_list_backtests(self, client):
        resp = await client.get("/api/backtests")
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)

    @pytest.mark.asyncio
    async def test_get_nonexistent_backtest(self, client):
        resp = await client.get("/api/backtests/99999")
        assert resp.status_code == 404

    @pytest.mark.asyncio
    async def test_get_existing_backtest(self, client):
        """Test retrieving the backtest run created by CLI."""
        resp = await client.get("/api/backtests")
        runs = resp.json()
        if runs:
            run_id = runs[0]["id"]
            resp = await client.get(f"/api/backtests/{run_id}")
            assert resp.status_code == 200
            data = resp.json()
            assert "metrics" in data
            assert "config" in data


class TestDataEndpoints:
    @pytest.mark.asyncio
    async def test_get_candles(self, client):
        resp = await client.get(
            "/api/data/candles",
            params={
                "symbol": "BTC/USDT",
                "timeframe": "4h",
                "start": "2025-07-01",
                "end": "2025-07-02",
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert isinstance(data, list)

    @pytest.mark.asyncio
    async def test_get_candles_invalid_timeframe(self, client):
        resp = await client.get(
            "/api/data/candles",
            params={
                "symbol": "BTC/USDT",
                "timeframe": "invalid",
                "start": "2025-07-01",
                "end": "2025-07-02",
            },
        )
        assert resp.status_code == 400

    @pytest.mark.asyncio
    async def test_get_indicators(self, client):
        resp = await client.get(
            "/api/data/indicators",
            params={
                "symbol": "BTC/USDT",
                "timeframe": "4h",
                "start": "2025-07-01",
                "end": "2025-07-02",
            },
        )
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)
