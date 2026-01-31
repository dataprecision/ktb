"""FastAPI application factory."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from ktb.config.settings import settings


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan — startup/shutdown."""
    yield


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    app = FastAPI(
        title="KTB — Ketav Trading Bot",
        description="Backtesting and trading API",
        version="0.1.0",
        lifespan=lifespan,
    )

    # CORS
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Register routes
    from ktb.api.routes.backtests import router as backtests_router
    from ktb.api.routes.data import router as data_router
    from ktb.api.routes.strategies import router as strategies_router

    app.include_router(backtests_router, prefix="/api")
    app.include_router(data_router, prefix="/api")
    app.include_router(strategies_router, prefix="/api")

    @app.get("/api/health")
    async def health():
        return {"status": "ok"}

    return app
