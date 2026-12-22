"use client";

import React from "react";
import { Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { CardKpiTrendOut } from "@/lib/api/types";
import { sparklineDomain } from "@/lib/chart";
import { useChartTheme, useThemeColor } from "@/lib/theme";

type TrendPoint = CardKpiTrendOut["points"][number];

/** A trend at a glance: earlier periods in grey, the card's own period in blue, a period that isn't over yet dashed. */
export function Sparkline({ points, name }: { points: TrendPoint[]; name: string }) {
  const { grid, tooltip } = useChartTheme();
  const earlier = useThemeColor("border-strong", "#8E8D88");
  const current = useThemeColor("data-1", "#257DE0");
  const surface = useThemeColor("surface", "#FFFFFF");
  const last = points.length - 1;
  const open = points[last]?.partial ?? false;
  const firstCurrent = points.findIndex((point) => point.current);
  const data = points.map((point, i) => ({
    ...point,
    earlier: i <= firstCurrent && !(open && i === last) ? point.value : null,
    now: i >= firstCurrent && !(open && i === last) ? point.value : null,
    open: open && i >= last - 1 ? point.value : null,
    end: i === last ? point.value : null,
  }));
  const line = { strokeWidth: 2, dot: false, activeDot: false, isAnimationActive: false } as const;

  return (
    <ResponsiveContainer width="100%" height="100%">
      <LineChart data={data} margin={{ top: 6, right: 6, bottom: 6, left: 6 }}>
        <XAxis dataKey="start" hide />
        <YAxis hide domain={sparklineDomain(points.flatMap((point) => (point.value === null ? [] : [point.value])))} />
        <Tooltip
          cursor={{ stroke: grid }}
          wrapperStyle={{ zIndex: 10 }}
          content={({ active, payload }) => {
            const point = active ? (payload?.[0]?.payload as TrendPoint | undefined) : undefined;
            if (!point) return null;
            return (
              <div style={tooltip.contentStyle}>
                <p style={tooltip.labelStyle}>{point.partial ? `${point.label} so far` : point.label}</p>
                <p style={tooltip.itemStyle}>{`${name}${tooltip.separator}${point.text ?? "—"}`}</p>
              </div>
            );
          }}
        />
        <Line {...line} dataKey="earlier" stroke={earlier} />
        <Line {...line} dataKey="now" stroke={current} />
        <Line {...line} dataKey="open" stroke={firstCurrent < last ? current : earlier} strokeDasharray="3 3" />
        <Line {...line} dataKey="end" stroke="none" dot={{ r: 5, fill: current, stroke: surface, strokeWidth: 2, strokeDasharray: "none" }} />
        <Line {...line} dataKey="value" stroke="none" activeDot={{ r: 4, fill: current, stroke: surface }} />
      </LineChart>
    </ResponsiveContainer>
  );
}
