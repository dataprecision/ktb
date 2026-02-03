"use client";

import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import * as api from "./api";
import type { BacktestRequest } from "./types";

export function useBacktests() {
  return useQuery({
    queryKey: ["backtests"],
    queryFn: api.listBacktests,
    refetchInterval: (query) => {
      const data = query.state.data;
      if (data?.some((r) => r.status === "running")) {
        return 3000;
      }
      return false;
    },
  });
}

export function useBacktest(id: number | null) {
  return useQuery({
    queryKey: ["backtest", id],
    queryFn: () => api.getBacktest(id!),
    enabled: id !== null,
    refetchInterval: (query) => {
      const data = query.state.data;
      if (data?.status === "running") {
        return 2000;
      }
      return false;
    },
  });
}

export function useBacktestTrades(id: number | null) {
  return useQuery({
    queryKey: ["backtest-trades", id],
    queryFn: () => api.getBacktestTrades(id!),
    enabled: id !== null,
  });
}

export function useBacktestEquity(id: number | null) {
  return useQuery({
    queryKey: ["backtest-equity", id],
    queryFn: () => api.getBacktestEquity(id!),
    enabled: id !== null,
  });
}

export function useBacktestRegimes(id: number | null) {
  return useQuery({
    queryKey: ["backtest-regimes", id],
    queryFn: () => api.getBacktestRegimes(id!),
    enabled: id !== null,
  });
}

export function useCreateBacktest() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (req: BacktestRequest) => api.createBacktest(req),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["backtests"] });
    },
  });
}

export function useDeleteBacktest() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.deleteBacktest(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["backtests"] });
    },
  });
}

export function useStrategies() {
  return useQuery({
    queryKey: ["strategies"],
    queryFn: api.listStrategies,
  });
}

export function useCandles(
  symbol: string,
  timeframe: string,
  start: string,
  end: string,
  enabled = true
) {
  return useQuery({
    queryKey: ["candles", symbol, timeframe, start, end],
    queryFn: () => api.getCandles(symbol, timeframe, start, end),
    enabled,
  });
}
