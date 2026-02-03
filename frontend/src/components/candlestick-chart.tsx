"use client";

import { useEffect, useRef } from "react";
import {
  createChart,
  CandlestickSeries,
  createSeriesMarkers,
  type IChartApi,
  ColorType,
} from "lightweight-charts";
import type { Candle, BacktestTrade } from "@/lib/types";

interface CandlestickChartProps {
  candles: Candle[];
  trades?: BacktestTrade[];
  height?: number;
}

export function CandlestickChart({
  candles,
  trades = [],
  height = 400,
}: CandlestickChartProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);

  useEffect(() => {
    if (!containerRef.current) return;

    const chart = createChart(containerRef.current, {
      height,
      layout: {
        background: { type: ColorType.Solid, color: "transparent" },
        textColor: "#a1a1aa",
        fontSize: 11,
      },
      grid: {
        vertLines: { color: "rgba(255, 255, 255, 0.05)" },
        horzLines: { color: "rgba(255, 255, 255, 0.05)" },
      },
      crosshair: {
        mode: 0,
      },
      rightPriceScale: {
        borderColor: "rgba(255, 255, 255, 0.1)",
      },
      timeScale: {
        borderColor: "rgba(255, 255, 255, 0.1)",
        timeVisible: true,
      },
    });

    const candleSeries = chart.addSeries(CandlestickSeries, {
      upColor: "#22c55e",
      downColor: "#ef4444",
      borderVisible: false,
      wickUpColor: "#22c55e",
      wickDownColor: "#ef4444",
    });

    const candleData = candles.map((c) => ({
      time: Math.floor(
        new Date(c.timestamp).getTime() / 1000
      ) as unknown as string,
      open: c.open,
      high: c.high,
      low: c.low,
      close: c.close,
    }));

    candleSeries.setData(candleData);

    // Add trade markers (v5 API) — no text labels to avoid crowding
    if (trades.length > 0) {
      const markers = trades
        .map((t) => ({
          time: Math.floor(
            new Date(t.timestamp).getTime() / 1000
          ) as unknown as string,
          position:
            t.side === "buy"
              ? ("belowBar" as const)
              : ("aboveBar" as const),
          color: t.side === "buy" ? "#22c55e" : "#ef4444",
          shape:
            t.side === "buy"
              ? ("arrowUp" as const)
              : ("arrowDown" as const),
          size: 1,
        }))
        .sort((a, b) => Number(a.time) - Number(b.time));

      createSeriesMarkers(candleSeries, markers);
    }

    // Show last ~30 days of 4h candles (180 bars) instead of entire range
    // User can scroll/zoom to see the rest
    const VISIBLE_BARS = 180;
    if (candleData.length > VISIBLE_BARS) {
      const from = candleData[candleData.length - VISIBLE_BARS].time;
      const to = candleData[candleData.length - 1].time;
      chart.timeScale().setVisibleRange({ from, to });
    } else {
      chart.timeScale().fitContent();
    }
    chartRef.current = chart;

    const handleResize = () => {
      if (containerRef.current) {
        chart.applyOptions({ width: containerRef.current.clientWidth });
      }
    };
    window.addEventListener("resize", handleResize);

    return () => {
      window.removeEventListener("resize", handleResize);
      chart.remove();
    };
  }, [candles, trades, height]);

  return <div ref={containerRef} className="w-full" />;
}
