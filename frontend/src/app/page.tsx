"use client";

import { useBacktests } from "@/lib/hooks";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { formatCurrency, formatPct, formatDate } from "@/lib/format";
import Link from "next/link";
import { TrendingUp, TrendingDown, Activity, DollarSign } from "lucide-react";

export default function DashboardPage() {
  const { data: runs, isLoading } = useBacktests();

  const completed = runs?.filter((r) => r.status === "completed") || [];
  const latest = completed[0];

  const totalRuns = completed.length;
  const bestReturn =
    completed.length > 0
      ? completed.reduce(
          (best, r) => (r.total_return_pct > best ? r.total_return_pct : best),
          -Infinity
        )
      : 0;
  const avgSharpe =
    completed.length > 0
      ? completed.reduce((sum, r) => sum + r.sharpe_ratio, 0) /
        completed.length
      : 0;

  if (isLoading) {
    return (
      <div className="space-y-6">
        <h1 className="text-2xl font-bold">Dashboard</h1>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {Array.from({ length: 4 }).map((_, i) => (
            <Skeleton key={i} className="h-28" />
          ))}
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold">Dashboard</h1>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Card>
          <CardHeader className="flex flex-row items-center justify-between pb-2">
            <CardTitle className="text-xs font-medium text-muted-foreground">
              Total Runs
            </CardTitle>
            <Activity className="h-4 w-4 text-muted-foreground" />
          </CardHeader>
          <CardContent>
            <p className="text-2xl font-bold">{totalRuns}</p>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex flex-row items-center justify-between pb-2">
            <CardTitle className="text-xs font-medium text-muted-foreground">
              Best Return
            </CardTitle>
            {bestReturn > 0 ? (
              <TrendingUp className="h-4 w-4 text-green-500" />
            ) : (
              <TrendingDown className="h-4 w-4 text-red-500" />
            )}
          </CardHeader>
          <CardContent>
            <p className="text-2xl font-bold">
              {totalRuns > 0 ? formatPct(bestReturn) : "-"}
            </p>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex flex-row items-center justify-between pb-2">
            <CardTitle className="text-xs font-medium text-muted-foreground">
              Avg Sharpe
            </CardTitle>
            <Activity className="h-4 w-4 text-muted-foreground" />
          </CardHeader>
          <CardContent>
            <p className="text-2xl font-bold">
              {totalRuns > 0 ? avgSharpe.toFixed(2) : "-"}
            </p>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex flex-row items-center justify-between pb-2">
            <CardTitle className="text-xs font-medium text-muted-foreground">
              Latest Equity
            </CardTitle>
            <DollarSign className="h-4 w-4 text-muted-foreground" />
          </CardHeader>
          <CardContent>
            <p className="text-2xl font-bold">
              {latest ? formatCurrency(latest.final_equity) : "-"}
            </p>
          </CardContent>
        </Card>
      </div>

      <div>
        <h2 className="mb-3 text-lg font-semibold">Recent Backtest Runs</h2>
        {runs && runs.length > 0 ? (
          <div className="space-y-2">
            {runs.slice(0, 10).map((run) => (
              <Link key={run.id} href={`/backtest?id=${run.id}`}>
                <Card className="transition-colors hover:bg-accent/50">
                  <CardContent className="flex items-center justify-between py-3">
                    <div className="flex items-center gap-4">
                      <span className="text-sm font-medium">
                        Run #{run.id}
                      </span>
                      <span className="text-xs text-muted-foreground">
                        {formatDate(run.start_date)} -{" "}
                        {formatDate(run.end_date)}
                      </span>
                      <Badge
                        variant={
                          run.status === "completed"
                            ? "default"
                            : run.status === "running"
                              ? "secondary"
                              : "destructive"
                        }
                        className="text-xs"
                      >
                        {run.status}
                      </Badge>
                    </div>
                    <div className="flex items-center gap-6 text-sm">
                      <span
                        className={
                          run.total_return_pct >= 0
                            ? "text-green-600 dark:text-green-400"
                            : "text-red-600 dark:text-red-400"
                        }
                      >
                        {formatPct(run.total_return_pct)}
                      </span>
                      <span className="text-muted-foreground">
                        Sharpe: {run.sharpe_ratio.toFixed(2)}
                      </span>
                      <span className="text-muted-foreground">
                        {formatCurrency(run.final_equity)}
                      </span>
                    </div>
                  </CardContent>
                </Card>
              </Link>
            ))}
          </div>
        ) : (
          <Card>
            <CardContent className="py-8 text-center text-muted-foreground">
              No backtest runs yet.{" "}
              <Link href="/backtest" className="text-primary underline">
                Run your first backtest
              </Link>
            </CardContent>
          </Card>
        )}
      </div>
    </div>
  );
}
