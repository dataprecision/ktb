"use client";

import {
  ResponsiveContainer,
  LineChart,
  Line,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
  Legend,
} from "recharts";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import type { BacktestSummary } from "@/lib/types";
import { formatCurrency, formatPct, formatDate } from "@/lib/format";

const COLORS = ["#3b82f6", "#22c55e", "#f59e0b", "#ef4444", "#8b5cf6"];

interface RunComparisonProps {
  runs: BacktestSummary[];
  equityCurves: Record<number, number[]>;
}

export function RunComparison({ runs, equityCurves }: RunComparisonProps) {
  // Build chart data: index-based with one column per run
  const maxLen = Math.max(
    ...runs.map((r) => (equityCurves[r.id] || []).length)
  );
  const chartData = Array.from({ length: maxLen }, (_, i) => {
    const entry: Record<string, number> = { idx: i };
    runs.forEach((run, runIdx) => {
      const curve = equityCurves[run.id] || [];
      if (i < curve.length) {
        entry[`run_${runIdx}`] = curve[i];
      }
    });
    return entry;
  });

  const metricRows = [
    {
      label: "Period",
      fn: (r: BacktestSummary) =>
        `${formatDate(r.start_date)} - ${formatDate(r.end_date)}`,
    },
    {
      label: "Capital",
      fn: (r: BacktestSummary) => formatCurrency(r.initial_capital),
    },
    {
      label: "Final Equity",
      fn: (r: BacktestSummary) => formatCurrency(r.final_equity),
    },
    {
      label: "Total Return",
      fn: (r: BacktestSummary) => formatPct(r.total_return_pct),
    },
    {
      label: "Sharpe",
      fn: (r: BacktestSummary) => r.sharpe_ratio.toFixed(2),
    },
    {
      label: "Total Trades",
      fn: (r: BacktestSummary) => String(r.total_trades),
    },
  ];

  return (
    <div className="space-y-6">
      <div>
        <h3 className="mb-3 text-sm font-medium">Equity Curves</h3>
        <ResponsiveContainer width="100%" height={350}>
          <LineChart data={chartData}>
            <CartesianGrid strokeDasharray="3 3" className="stroke-border" />
            <XAxis
              dataKey="idx"
              tick={{ fontSize: 11 }}
              interval="preserveStartEnd"
            />
            <YAxis
              tick={{ fontSize: 11 }}
              tickFormatter={(v: number) => `$${(v / 1000).toFixed(1)}k`}
            />
            <Tooltip
              contentStyle={{
                backgroundColor: "hsl(var(--popover))",
                border: "1px solid hsl(var(--border))",
                borderRadius: "6px",
                fontSize: "12px",
              }}
            />
            <Legend />
            {runs.map((run, idx) => (
              <Line
                key={run.id}
                type="monotone"
                dataKey={`run_${idx}`}
                name={`Run #${run.id}`}
                stroke={COLORS[idx % COLORS.length]}
                strokeWidth={2}
                dot={false}
              />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>

      <div>
        <h3 className="mb-3 text-sm font-medium">Metrics Comparison</h3>
        <div className="rounded-md border">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead className="text-xs">Metric</TableHead>
                {runs.map((run, idx) => (
                  <TableHead key={run.id} className="text-xs">
                    <span
                      className="mr-1.5 inline-block h-2 w-2 rounded-full"
                      style={{
                        backgroundColor: COLORS[idx % COLORS.length],
                      }}
                    />
                    Run #{run.id}
                  </TableHead>
                ))}
              </TableRow>
            </TableHeader>
            <TableBody>
              {metricRows.map((row) => (
                <TableRow key={row.label}>
                  <TableCell className="text-xs font-medium">
                    {row.label}
                  </TableCell>
                  {runs.map((run) => (
                    <TableCell key={run.id} className="text-xs">
                      {row.fn(run)}
                    </TableCell>
                  ))}
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      </div>
    </div>
  );
}
