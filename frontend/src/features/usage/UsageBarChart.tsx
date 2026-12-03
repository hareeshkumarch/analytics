"use client";

import React from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { niceTicks, tickDomain } from "@/lib/chart";
import { useChartTheme, useThemeColor } from "@/lib/theme";

export function UsageBarChart({
  data,
  dataKey,
  seriesLabel,
  formatAxis,
  formatValue,
}: {
  /** Each point's `label` is its axis tick and `title` its full time in the tooltip. */
  data: (Record<string, string | number> & { label: string; title: string })[];
  dataKey: string;
  seriesLabel: string;
  formatAxis: (value: number) => string;
  formatValue: (value: number) => string;
}) {
  const { grid: gridColor, axis: axisColor, tooltip } = useChartTheme();
  const barColor = useThemeColor("data-1", "#257DE0");
  const values = data.map((p) => Number(p[dataKey]) || 0);
  const ticks = niceTicks(values);
  return (
    <ResponsiveContainer width="100%" height="100%">
      <BarChart data={data} margin={{ top: 4, right: 4, bottom: 0, left: 0 }}>
        <CartesianGrid stroke={gridColor} vertical={false} />
        <XAxis dataKey="label" stroke={axisColor} fontSize={12} tickLine={false} axisLine={false} minTickGap={12} />
        <YAxis
          stroke={axisColor}
          fontSize={12}
          tickLine={false}
          axisLine={false}
          width={56}
          interval={0}
          ticks={ticks}
          domain={tickDomain(ticks, values)}
          tickFormatter={(v) => formatAxis(Number(v))}
        />
        <Tooltip
          {...tooltip}
          cursor={{ fill: gridColor, fillOpacity: 0.45 }}
          labelFormatter={(label, payload) => String(payload?.[0]?.payload?.title ?? label)}
          formatter={(value) => [formatValue(Number(value)), seriesLabel]}
        />
        <Bar dataKey={dataKey} fill={barColor} maxBarSize={36} radius={[2, 2, 0, 0]} isAnimationActive={false} />
      </BarChart>
    </ResponsiveContainer>
  );
}
