"use client";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { BacktestMetrics } from "@/lib/types";
import { formatCurrency, formatPct, formatNumber } from "@/lib/format";
import { cn } from "@/lib/utils";

interface MetricsPanelProps {
  metrics: BacktestMetrics;
}

interface MetricCardProps {
  label: string;
  value: string;
  positive?: boolean | null;
}

function MetricCard({ label, value, positive }: MetricCardProps) {
  return (
    <Card>
      <CardHeader className="pb-2">
        <CardTitle className="text-xs font-medium text-muted-foreground">
          {label}
        </CardTitle>
      </CardHeader>
      <CardContent>
        <p
          className={cn(
            "text-xl font-bold",
            positive === true && "text-green-600 dark:text-green-400",
            positive === false && "text-red-600 dark:text-red-400"
          )}
        >
          {value}
        </p>
      </CardContent>
    </Card>
  );
}

export function MetricsPanel({ metrics }: MetricsPanelProps) {
  const cards: MetricCardProps[] = [
    {
      label: "Total Return",
      value: formatPct(metrics.total_return_pct),
      positive:
        metrics.total_return_pct > 0
          ? true
          : metrics.total_return_pct < 0
            ? false
            : null,
    },
    {
      label: "Final Equity",
      value: formatCurrency(metrics.final_equity),
      positive: null,
    },
    {
      label: "Sharpe Ratio",
      value: formatNumber(metrics.sharpe_ratio),
      positive:
        metrics.sharpe_ratio > 0
          ? true
          : metrics.sharpe_ratio < 0
            ? false
            : null,
    },
    {
      label: "Sortino Ratio",
      value: formatNumber(metrics.sortino_ratio),
      positive:
        metrics.sortino_ratio > 0
          ? true
          : metrics.sortino_ratio < 0
            ? false
            : null,
    },
    {
      label: "Max Drawdown",
      value: formatPct(metrics.max_drawdown_pct),
      positive: false,
    },
    {
      label: "DD Duration",
      value: `${metrics.max_drawdown_duration_bars} bars`,
      positive: null,
    },
    {
      label: "Win Rate",
      value: formatPct(metrics.win_rate),
      positive:
        metrics.win_rate > 50 ? true : metrics.win_rate < 50 ? false : null,
    },
    {
      label: "Profit Factor",
      value: formatNumber(metrics.profit_factor),
      positive:
        metrics.profit_factor > 1
          ? true
          : metrics.profit_factor < 1
            ? false
            : null,
    },
    {
      label: "Total Trades",
      value: String(metrics.total_trades),
      positive: null,
    },
    {
      label: "Annualized",
      value: formatPct(metrics.annualized_return_pct),
      positive:
        metrics.annualized_return_pct > 0
          ? true
          : metrics.annualized_return_pct < 0
            ? false
            : null,
    },
    {
      label: "Calmar Ratio",
      value: formatNumber(metrics.calmar_ratio),
      positive: null,
    },
    {
      label: "Total Fees",
      value: formatCurrency(metrics.total_fees),
      positive: null,
    },
  ];

  return (
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-6">
      {cards.map((card) => (
        <MetricCard key={card.label} {...card} />
      ))}
    </div>
  );
}
