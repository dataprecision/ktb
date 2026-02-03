"""Sweep results analysis — SQL-based aggregation across param_sweep_runs."""

from __future__ import annotations

from sqlalchemy import func, text
from sqlalchemy.ext.asyncio import AsyncSession

from ktb.models.sweep import ParamSweepRun


class SweepAnalyzer:
    """Analyzes parameter sweep results stored in DB."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def sweep_summary(self, sweep_id: str) -> dict:
        """Get high-level summary of a sweep run."""
        result = await self.session.execute(
            text("""
                SELECT
                    COUNT(*) as total_runs,
                    COUNT(DISTINCT period_label) as num_periods,
                    COUNT(DISTINCT (grid_range_pct || '-' || num_levels || '-' || stop_loss_pct)) as num_combos,
                    MIN(period_start) as earliest,
                    MAX(period_end) as latest
                FROM param_sweep_runs
                WHERE sweep_id = :sweep_id
            """),
            {"sweep_id": sweep_id},
        )
        row = result.fetchone()
        if not row:
            return {}
        return {
            "sweep_id": sweep_id,
            "total_runs": row[0],
            "num_periods": row[1],
            "num_combos": row[2],
            "earliest": row[3],
            "latest": row[4],
        }

    async def best_params_by_condition(
        self,
        sweep_id: str,
        metric: str = "sharpe_ratio",
        top_n: int = 5,
    ) -> dict[str, list[dict]]:
        """Find top N params for each market condition, ranked by metric.

        Returns dict mapping market_label -> list of param results.
        """
        valid_metrics = {
            "sharpe_ratio", "total_return_pct", "sortino_ratio",
            "calmar_ratio", "profit_factor", "win_rate",
        }
        if metric not in valid_metrics:
            raise ValueError(f"Invalid metric '{metric}'. Valid: {valid_metrics}")

        result = await self.session.execute(
            text(f"""
                WITH ranked AS (
                    SELECT
                        market_label,
                        grid_range_pct, num_levels, stop_loss_pct,
                        AVG(total_return_pct) as avg_return,
                        AVG(sharpe_ratio) as avg_sharpe,
                        AVG(max_drawdown_pct) as avg_drawdown,
                        AVG(win_rate) as avg_win_rate,
                        AVG(profit_factor) as avg_profit_factor,
                        AVG(total_trades) as avg_trades,
                        COUNT(*) as num_periods,
                        ROW_NUMBER() OVER (
                            PARTITION BY market_label
                            ORDER BY AVG({metric}) DESC
                        ) as rank
                    FROM param_sweep_runs
                    WHERE sweep_id = :sweep_id
                    GROUP BY market_label, grid_range_pct, num_levels, stop_loss_pct
                )
                SELECT * FROM ranked WHERE rank <= :top_n
                ORDER BY market_label, rank
            """),
            {"sweep_id": sweep_id, "top_n": top_n},
        )

        rows = result.fetchall()
        grouped: dict[str, list[dict]] = {}
        for row in rows:
            label = row[0]
            if label not in grouped:
                grouped[label] = []
            grouped[label].append({
                "grid_range_pct": row[1],
                "num_levels": row[2],
                "stop_loss_pct": row[3],
                "avg_return": round(row[4], 2),
                "avg_sharpe": round(row[5], 2),
                "avg_drawdown": round(row[6], 2),
                "avg_win_rate": round(row[7], 1),
                "avg_profit_factor": round(row[8], 2),
                "avg_trades": round(row[9], 1),
                "num_periods": row[10],
                "rank": row[11],
            })
        return grouped

    async def consistency_scores(
        self,
        sweep_id: str,
        top_n: int = 10,
    ) -> list[dict]:
        """Rank params by consistency — how many quarters were profitable.

        Returns list sorted by profitable_pct descending.
        """
        result = await self.session.execute(
            text("""
                SELECT
                    grid_range_pct, num_levels, stop_loss_pct,
                    COUNT(*) as total_periods,
                    SUM(CASE WHEN total_return_pct > 0 THEN 1 ELSE 0 END) as profitable_periods,
                    AVG(sharpe_ratio) as avg_sharpe,
                    AVG(total_return_pct) as avg_return,
                    AVG(max_drawdown_pct) as avg_drawdown
                FROM param_sweep_runs
                WHERE sweep_id = :sweep_id
                GROUP BY grid_range_pct, num_levels, stop_loss_pct
                ORDER BY
                    SUM(CASE WHEN total_return_pct > 0 THEN 1 ELSE 0 END)::float / COUNT(*) DESC,
                    AVG(sharpe_ratio) DESC
                LIMIT :top_n
            """),
            {"sweep_id": sweep_id, "top_n": top_n},
        )

        rows = result.fetchall()
        return [
            {
                "grid_range_pct": row[0],
                "num_levels": row[1],
                "stop_loss_pct": row[2],
                "total_periods": row[3],
                "profitable_periods": row[4],
                "profitable_pct": round(row[4] / row[3] * 100, 1) if row[3] > 0 else 0,
                "avg_sharpe": round(row[5], 2),
                "avg_return": round(row[6], 2),
                "avg_drawdown": round(row[7], 2),
            }
            for row in rows
        ]

    async def period_breakdown(
        self,
        sweep_id: str,
        grid_range_pct: float,
        num_levels: int,
        stop_loss_pct: float,
    ) -> list[dict]:
        """Get period-by-period results for a specific param combo."""
        result = await self.session.execute(
            text("""
                SELECT
                    period_label, market_label,
                    avg_return_pct, avg_volatility, avg_adx,
                    total_return_pct, sharpe_ratio, max_drawdown_pct,
                    win_rate, profit_factor, total_trades, total_fees,
                    initial_capital, final_equity
                FROM param_sweep_runs
                WHERE sweep_id = :sweep_id
                    AND grid_range_pct = :grp
                    AND num_levels = :nl
                    AND stop_loss_pct = :slp
                ORDER BY period_start
            """),
            {
                "sweep_id": sweep_id,
                "grp": grid_range_pct,
                "nl": num_levels,
                "slp": stop_loss_pct,
            },
        )

        rows = result.fetchall()
        return [
            {
                "period_label": row[0],
                "market_label": row[1],
                "mkt_return_pct": row[2],
                "mkt_volatility": row[3],
                "mkt_adx": row[4],
                "total_return_pct": row[5],
                "sharpe_ratio": row[6],
                "max_drawdown_pct": row[7],
                "win_rate": row[8],
                "profit_factor": row[9],
                "total_trades": row[10],
                "total_fees": row[11],
                "initial_capital": row[12],
                "final_equity": row[13],
            }
            for row in rows
        ]

    async def market_condition_summary(self, sweep_id: str) -> list[dict]:
        """Summary of market conditions across all periods."""
        result = await self.session.execute(
            text("""
                SELECT DISTINCT ON (period_label)
                    period_label, market_label,
                    avg_return_pct, avg_volatility, avg_adx,
                    period_start, period_end
                FROM param_sweep_runs
                WHERE sweep_id = :sweep_id
                ORDER BY period_label, id
            """),
            {"sweep_id": sweep_id},
        )

        rows = result.fetchall()
        return [
            {
                "period_label": row[0],
                "market_label": row[1],
                "return_pct": row[2],
                "volatility": row[3],
                "adx": row[4],
                "start": row[5],
                "end": row[6],
            }
            for row in rows
        ]

    async def get_latest_sweep_id(self) -> str | None:
        """Get the most recent sweep_id."""
        result = await self.session.execute(
            text("""
                SELECT sweep_id FROM param_sweep_runs
                ORDER BY created_at DESC
                LIMIT 1
            """),
        )
        row = result.fetchone()
        return row[0] if row else None
