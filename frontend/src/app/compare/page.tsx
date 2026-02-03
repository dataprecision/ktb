"use client";

import { useState, useEffect } from "react";
import { useBacktests } from "@/lib/hooks";
import { RunComparison } from "@/components/run-comparison";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { formatDate, formatPct } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { BacktestSummary, EquityCurveResponse } from "@/lib/types";
import * as api from "@/lib/api";

export default function ComparePage() {
  const { data: runs, isLoading } = useBacktests();
  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  const [equityCurves, setEquityCurves] = useState<
    Record<number, number[]>
  >({});
  const [loadingEquity, setLoadingEquity] = useState(false);

  const completedRuns =
    runs?.filter((r) => r.status === "completed") || [];
  const selectedRuns = completedRuns.filter((r) =>
    selectedIds.includes(r.id)
  );

  const toggleRun = (id: number) => {
    setSelectedIds((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]
    );
  };

  useEffect(() => {
    const missing = selectedIds.filter((id) => !equityCurves[id]);
    if (missing.length === 0) return;

    setLoadingEquity(true);
    Promise.all(
      missing.map(async (id) => {
        const data = await api.getBacktestEquity(id);
        return { id, data };
      })
    )
      .then((results) => {
        setEquityCurves((prev) => {
          const next = { ...prev };
          results.forEach((r) => {
            next[r.id] = r.data.equity;
          });
          return next;
        });
      })
      .finally(() => setLoadingEquity(false));
  }, [selectedIds]);

  if (isLoading) {
    return (
      <div className="space-y-6">
        <h1 className="text-2xl font-bold">Compare Runs</h1>
        <Skeleton className="h-64" />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold">Compare Runs</h1>

      <Card>
        <CardHeader>
          <CardTitle className="text-sm">
            Select Runs to Compare ({selectedIds.length} selected)
          </CardTitle>
        </CardHeader>
        <CardContent>
          {completedRuns.length === 0 ? (
            <p className="text-sm text-muted-foreground">
              No completed backtest runs available.
            </p>
          ) : (
            <div className="space-y-2">
              {completedRuns.map((run) => {
                const selected = selectedIds.includes(run.id);
                return (
                  <button
                    key={run.id}
                    onClick={() => toggleRun(run.id)}
                    className={cn(
                      "flex w-full items-center justify-between rounded-md border p-3 text-left transition-colors",
                      selected
                        ? "border-primary bg-primary/5"
                        : "border-border hover:bg-accent/50"
                    )}
                  >
                    <div className="flex items-center gap-3">
                      <div
                        className={cn(
                          "h-3 w-3 rounded-sm border-2",
                          selected
                            ? "border-primary bg-primary"
                            : "border-muted-foreground"
                        )}
                      />
                      <span className="text-sm font-medium">
                        Run #{run.id}
                      </span>
                      <span className="text-xs text-muted-foreground">
                        {formatDate(run.start_date)} -{" "}
                        {formatDate(run.end_date)}
                      </span>
                    </div>
                    <div className="flex items-center gap-4 text-xs">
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
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </CardContent>
      </Card>

      {selectedRuns.length >= 2 && (
        <Card>
          <CardHeader>
            <CardTitle className="text-sm">Comparison</CardTitle>
          </CardHeader>
          <CardContent>
            {loadingEquity ? (
              <Skeleton className="h-[350px]" />
            ) : (
              <RunComparison
                runs={selectedRuns}
                equityCurves={equityCurves}
              />
            )}
          </CardContent>
        </Card>
      )}

      {selectedRuns.length === 1 && (
        <Card>
          <CardContent className="py-8 text-center text-muted-foreground">
            Select at least 2 runs to compare.
          </CardContent>
        </Card>
      )}
    </div>
  );
}
