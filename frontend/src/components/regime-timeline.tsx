"use client";

import { regimeColor, regimeLabel } from "@/lib/format";
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "@/components/ui/tooltip";

interface RegimeTimelineProps {
  regimes: string[];
}

interface RegimeSegment {
  regime: string;
  startIdx: number;
  endIdx: number;
}

export function RegimeTimeline({ regimes }: RegimeTimelineProps) {
  if (regimes.length === 0) return null;

  // Collapse consecutive same-regime values into segments
  const segments: RegimeSegment[] = [];
  let current: RegimeSegment = {
    regime: regimes[0],
    startIdx: 0,
    endIdx: 0,
  };

  for (let i = 1; i < regimes.length; i++) {
    if (regimes[i] === current.regime) {
      current.endIdx = i;
    } else {
      segments.push(current);
      current = {
        regime: regimes[i],
        startIdx: i,
        endIdx: i,
      };
    }
  }
  segments.push(current);

  const total = regimes.length;
  const uniqueRegimes = [...new Set(regimes)];

  return (
    <div className="space-y-2">
      <TooltipProvider>
        <div className="flex h-6 w-full overflow-hidden rounded-md">
          {segments.map((seg, i) => {
            const width = ((seg.endIdx - seg.startIdx + 1) / total) * 100;
            return (
              <Tooltip key={i}>
                <TooltipTrigger asChild>
                  <div
                    className="h-full transition-opacity hover:opacity-80"
                    style={{
                      width: `${width}%`,
                      backgroundColor: regimeColor(seg.regime),
                      minWidth: "2px",
                    }}
                  />
                </TooltipTrigger>
                <TooltipContent>
                  <p className="text-xs font-medium">
                    {regimeLabel(seg.regime)}
                  </p>
                  <p className="text-xs text-muted-foreground">
                    Bar {seg.startIdx} - {seg.endIdx}
                  </p>
                </TooltipContent>
              </Tooltip>
            );
          })}
        </div>
      </TooltipProvider>
      <div className="flex gap-4">
        {uniqueRegimes.map((r) => (
          <div
            key={r}
            className="flex items-center gap-1.5 text-xs text-muted-foreground"
          >
            <div
              className="h-2.5 w-2.5 rounded-sm"
              style={{ backgroundColor: regimeColor(r) }}
            />
            {regimeLabel(r)}
          </div>
        ))}
      </div>
    </div>
  );
}
