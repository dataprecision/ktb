"""KTB CLI — grows with each phase."""

import typer

app = typer.Typer(
    name="ktb",
    help="KTB — Ketav Trading Bot CLI",
    no_args_is_help=True,
)


@app.command()
def version():
    """Print the KTB version."""
    from ktb import __version__

    typer.echo(f"KTB v{__version__}")


@app.command()
def check():
    """Verify environment: DB connection, Redis, key imports."""
    import asyncio

    async def _check():
        errors = []

        # Check DB
        try:
            from sqlalchemy import text

            from ktb.models.base import engine

            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
            typer.echo("[OK] PostgreSQL connected")
        except Exception as e:
            errors.append(f"[FAIL] PostgreSQL: {e}")
            typer.echo(errors[-1])

        # Check Redis
        try:
            import redis.asyncio as aioredis

            from ktb.config.settings import settings

            r = aioredis.from_url(settings.redis_url)
            await r.ping()
            await r.aclose()
            typer.echo("[OK] Redis connected")
        except Exception as e:
            errors.append(f"[FAIL] Redis: {e}")
            typer.echo(errors[-1])

        # Check key imports
        for lib in ["ccxt", "talib", "numpy", "fastapi", "structlog"]:
            try:
                __import__(lib)
                typer.echo(f"[OK] import {lib}")
            except ImportError as e:
                errors.append(f"[FAIL] import {lib}: {e}")
                typer.echo(errors[-1])

        if errors:
            raise typer.Exit(code=1)
        typer.echo("\nAll checks passed.")

    asyncio.run(_check())


if __name__ == "__main__":
    app()
