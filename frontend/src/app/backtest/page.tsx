"use client";

import { useSearchParams } from "next/navigation";
import { useState, useEffect, Suspense } from "react";
import { ParameterForm } from "@/components/parameter-form";
import { MetricsPanel } from "@/components/metrics-panel";
import { EquityCurve } from "@/components/equity-curve";
import { DrawdownChart } from "@/components/drawdown-chart";
import { RegimeTimeline } from "@/components/regime-timeline";
import { CandlestickChart } from "@/components/candlestick-chart";
import { TradeTable } from "@/components/trade-table";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import {
  useBacktest,
  useBacktestEquity,
  useBacktestRegimes,
  useBacktestTrades,
  useCreateBacktest,
  useCandles,
} from "@/lib/hooks";
import type { BacktestRequest } from "@/lib/types";
import { formatDate } from "@/lib/format";
import { Loader2 } from "lucide-react";

function BacktestContent() {
  const searchParams = useSearchParams();
  const idParam = searchParams.get("id");
  const [selectedId, setSelectedId] = useState<number | null>(
    idParam ? parseInt(idParam) : null
  );

  useEffect(() => {
    if (idParam) setSelectedId(parseInt(idParam));
  }, [idParam]);

  const createBacktest = useCreateBacktest();
  const { data: run, isLoading: runLoading } = useBacktest(selectedId);
  const { data: equityData } = useBacktestEquity(
    run?.status === "completed" ? selectedId : null
  );
  const { data: regimeData } = useBacktestRegimes(
    run?.status === "completed" ? selectedId : null
  );
  const { data: trades } = useBacktestTrades(
    run?.status === "completed" ? selectedId : null
  );
  const { data: candles } = useCandles(
    "BTC/USDT",
    "4h",
    run?.start_date || "",
    run?.end_date || "",
    run?.status === "completed"
  );

  const handleSubmit = async (req: BacktestRequest) => {
    const result = await createBacktest.mutateAsync(req);
    setSelectedId(result.id);
  };

  const isRunning = run?.status === "running";

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold">Backtest Runner</h1>

      <ParameterForm
        onSubmit={handleSubmit}
        isLoading={createBacktest.isPending}
      />

      {selectedId && runLoading && (
        <div className="space-y-4">
          <Skeleton className="h-8 w-48" />
          <Skeleton className="h-64" />
        </div>
      )}

      {isRunning && (
        <Card>
          <CardContent className="flex items-center justify-center gap-3 py-12">
            <Loader2 className="h-6 w-6 animate-spin text-primary" />
            <p className="text-sm text-muted-foreground">
              Backtest is running... This may take a moment.
            </p>
          </CardContent>
        </Card>
      )}

      {run?.status === "failed" && (
        <Card>
          <CardContent className="py-8 text-center text-destructive">
            Backtest failed. Check server logs for details.
          </CardContent>
        </Card>
      )}

      {run?.status === "completed" && run.metrics && (
        <div className="space-y-6">
          <div className="flex items-center gap-3">
            <h2 className="text-lg font-semibold">Run #{run.id}</h2>
            <Badge>Completed</Badge>
            <span className="text-sm text-muted-foreground">
              {formatDate(run.start_date)} - {formatDate(run.end_date)}
            </span>
          </div>

          <MetricsPanel metrics={run.metrics} />

          {regimeData && regimeData.regimes.length > 0 && (
            <Card>
              <CardHeader>
                <CardTitle className="text-sm">Market Regime</CardTitle>
              </CardHeader>
              <CardContent>
                <RegimeTimeline regimes={regimeData.regimes} />
              </CardContent>
            </Card>
          )}

          <Tabs defaultValue="equity">
            <TabsList>
              <TabsTrigger value="equity">Equity Curve</TabsTrigger>
              <TabsTrigger value="drawdown">Drawdown</TabsTrigger>
              <TabsTrigger value="candles">Price Chart</TabsTrigger>
            </TabsList>

            <TabsContent value="equity">
              <Card>
                <CardContent className="pt-6">
                  {equityData ? (
                    <EquityCurve data={equityData.equity} height={350} />
                  ) : (
                    <Skeleton className="h-[350px]" />
                  )}
                </CardContent>
              </Card>
            </TabsContent>

            <TabsContent value="drawdown">
              <Card>
                <CardContent className="pt-6">
                  {equityData ? (
                    <DrawdownChart
                      equityCurve={equityData.equity}
                      height={250}
                    />
                  ) : (
                    <Skeleton className="h-[250px]" />
                  )}
                </CardContent>
              </Card>
            </TabsContent>

            <TabsContent value="candles">
              <Card>
                <CardContent className="pt-6">
                  {candles ? (
                    <CandlestickChart
                      candles={candles}
                      trades={trades}
                      height={450}
                    />
                  ) : (
                    <Skeleton className="h-[450px]" />
                  )}
                </CardContent>
              </Card>
            </TabsContent>
          </Tabs>

          {trades && (
            <Card>
              <CardHeader>
                <CardTitle className="text-sm">Trades</CardTitle>
              </CardHeader>
              <CardContent>
                <TradeTable trades={trades} />
              </CardContent>
            </Card>
          )}
        </div>
      )}
    </div>
  );
}

export default function BacktestPage() {
  return (
    <Suspense
      fallback={
        <div className="space-y-6">
          <h1 className="text-2xl font-bold">Backtest Runner</h1>
          <Skeleton className="h-48" />
        </div>
      }
    >
      <BacktestContent />
    </Suspense>
  );
}
