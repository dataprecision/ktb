import type {
  BacktestSummary,
  BacktestDetail,
  BacktestTrade,
  EquityCurveResponse,
  RegimeHistoryResponse,
  Candle,
  IndicatorPoint,
  StrategyConfig,
  BacktestRequest,
} from "./types";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

async function fetchAPI<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...init?.headers,
    },
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(`API error ${res.status}: ${text}`);
  }
  return res.json() as Promise<T>;
}

// Backtests
export async function listBacktests(): Promise<BacktestSummary[]> {
  return fetchAPI("/api/backtests");
}

export async function getBacktest(id: number): Promise<BacktestDetail> {
  return fetchAPI(`/api/backtests/${id}`);
}

export async function createBacktest(
  req: BacktestRequest
): Promise<BacktestSummary> {
  return fetchAPI("/api/backtests", {
    method: "POST",
    body: JSON.stringify(req),
  });
}

export async function deleteBacktest(id: number): Promise<void> {
  await fetchAPI(`/api/backtests/${id}`, { method: "DELETE" });
}

export async function getBacktestTrades(
  id: number,
  offset = 0,
  limit = 100
): Promise<BacktestTrade[]> {
  return fetchAPI(
    `/api/backtests/${id}/trades?offset=${offset}&limit=${limit}`
  );
}

export async function getBacktestEquity(
  id: number
): Promise<EquityCurveResponse> {
  return fetchAPI(`/api/backtests/${id}/equity`);
}

export async function getBacktestRegimes(
  id: number
): Promise<RegimeHistoryResponse> {
  return fetchAPI(`/api/backtests/${id}/regimes`);
}

// Data
export async function getCandles(
  symbol: string,
  timeframe: string,
  start: string,
  end: string
): Promise<Candle[]> {
  const params = new URLSearchParams({ symbol, timeframe, start, end });
  return fetchAPI(`/api/data/candles?${params}`);
}

export async function getIndicators(
  symbol: string,
  timeframe: string,
  start: string,
  end: string
): Promise<IndicatorPoint[]> {
  const params = new URLSearchParams({ symbol, timeframe, start, end });
  return fetchAPI(`/api/data/indicators?${params}`);
}

// Strategies
export async function listStrategies(): Promise<StrategyConfig[]> {
  return fetchAPI("/api/strategies");
}
