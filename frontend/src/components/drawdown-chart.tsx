"use client";

import {
  ResponsiveContainer,
  AreaChart,
  Area,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
} from "recharts";
import { formatPct } from "@/lib/format";

interface DrawdownChartProps {
  equityCurve: number[];
  height?: number;
}

export function DrawdownChart({
  equityCurve,
  height = 200,
}: DrawdownChartProps) {
  // Compute drawdown from equity curve
  let peak = equityCurve[0] || 0;
  const chartData = equityCurve.map((equity, i) => {
    if (equity > peak) peak = equity;
    const dd = peak > 0 ? ((equity - peak) / peak) * 100 : 0;
    return { idx: i, drawdown: dd };
  });

  return (
    <ResponsiveContainer width="100%" height={height}>
      <AreaChart data={chartData}>
        <CartesianGrid strokeDasharray="3 3" className="stroke-border" />
        <XAxis
          dataKey="idx"
          tick={{ fontSize: 11 }}
          interval="preserveStartEnd"
          className="text-muted-foreground"
        />
        <YAxis
          tick={{ fontSize: 11 }}
          tickFormatter={(v: number) => `${v.toFixed(0)}%`}
          className="text-muted-foreground"
        />
        <Tooltip
          formatter={(value) => [formatPct(value as number), "Drawdown"]}
          contentStyle={{
            backgroundColor: "hsl(var(--popover))",
            border: "1px solid hsl(var(--border))",
            borderRadius: "6px",
            fontSize: "12px",
          }}
        />
        <Area
          type="monotone"
          dataKey="drawdown"
          stroke="#ef4444"
          fill="#ef444433"
          strokeWidth={1.5}
        />
      </AreaChart>
    </ResponsiveContainer>
  );
}
