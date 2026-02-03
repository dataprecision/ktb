/** Format as $X,XXX.XX */
export function formatCurrency(value: number): string {
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(value);
}

/** Format a direct percentage value (e.g., -5.54 -> "-5.54%") */
export function formatPct(value: number): string {
  return `${value.toFixed(2)}%`;
}

export function formatNumber(value: number, decimals = 2): string {
  return value.toFixed(decimals);
}

export function formatDate(dateStr: string): string {
  return new Date(dateStr).toLocaleDateString("en-US", {
    year: "numeric",
    month: "short",
    day: "numeric",
  });
}

export function formatDateTime(dateStr: string): string {
  return new Date(dateStr).toLocaleString("en-US", {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function regimeColor(regime: string): string {
  switch (regime.toLowerCase()) {
    case "ranging":
      return "#3b82f6"; // blue
    case "trending_up":
      return "#22c55e"; // green
    case "trending_down":
      return "#ef4444"; // red
    case "high_volatility":
      return "#f59e0b"; // amber
    default:
      return "#6b7280"; // gray
  }
}

export function regimeLabel(regime: string): string {
  switch (regime.toLowerCase()) {
    case "ranging":
      return "Ranging";
    case "trending_up":
      return "Trend Up";
    case "trending_down":
      return "Trend Down";
    case "high_volatility":
      return "High Vol";
    default:
      return regime;
  }
}
