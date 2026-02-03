// Matches BacktestSummary from API
export interface BacktestSummary {
  id: number;
  start_date: string;
  end_date: string;
  status: "running" | "completed" | "failed";
  initial_capital: number;
  final_equity: number;
  total_return_pct: number;
  sharpe_ratio: number;
  total_trades: number;
  created_at: string;
}

// Matches MetricsResponse from API (values are direct percentages: -5.54 = -5.54%)
export interface BacktestMetrics {
  total_return_pct: number;
  annualized_return_pct: number;
  sharpe_ratio: number;
  sortino_ratio: number;
  max_drawdown_pct: number;
  max_drawdown_duration_bars: number;
  win_rate: number;
  profit_factor: number;
  calmar_ratio: number;
  total_trades: number;
  total_fees: number;
  final_equity: number;
}

// Matches BacktestDetail from API
export interface BacktestDetail extends BacktestSummary {
  metrics: BacktestMetrics;
  config: Record<string, unknown>;
}

// Matches TradeResponse from API
export interface BacktestTrade {
  id: number;
  timestamp: string;
  symbol: string;
  side: string;
  amount: number;
  price: number;
  fee: number;
  pnl: number;
  strategy: string;
}

// Matches EquityCurveResponse from API
export interface EquityCurveResponse {
  equity: number[];
  timestamps?: string[];
}

// Matches RegimeHistoryResponse from API
export interface RegimeHistoryResponse {
  regimes: string[];
}

export interface Candle {
  timestamp: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export interface IndicatorPoint {
  timestamp: string;
  [key: string]: number | string;
}

export interface StrategyConfig {
  name: string;
  description: string;
  params: Record<string, ParamSchema>;
}

export interface ParamSchema {
  type: string;
  default: number | string | boolean;
  min?: number;
  max?: number;
  description: string;
}

export interface BacktestRequest {
  start_date: string;
  end_date: string;
  initial_capital: number;
}
