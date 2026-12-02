"use client";

import React from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { useChartTheme, useThemeColor } from "@/lib/theme";

export function UsageBarChart({
  data,
  dataKey,
  seriesLabel,
  formatAxis,
  formatValue,
}: {
  data: Record<string, string | number>[];
  dataKey: string;
  seriesLabel: string;
  formatAxis: (value: number) => string;
  formatValue: (value: number) => string;
}) {
  const { grid: gridColor, axis: axisColor, tooltip } = useChartTheme();
  const barColor = useThemeColor("data-1", "#257DE0");
  return (
    <ResponsiveContainer width="100%" height="100%">
      <BarChart data={data} margin={{ top: 4, right: 4, bottom: 0, left: 0 }}>
        <CartesianGrid stroke={gridColor} vertical={false} />
        <XAxis dataKey="label" stroke={axisColor} fontSize={11} tickLine={false} axisLine={false} minTickGap={12} />
        <YAxis stroke={axisColor} fontSize={11} tickLine={false} axisLine={false} width={56} tickFormatter={(v) => formatAxis(Number(v))} />
        <Tooltip
          cursor={{ fill: gridColor, fillOpacity: 0.45 }}
          formatter={(value) => [formatValue(Number(value)), seriesLabel]}
          contentStyle={tooltip}
        />
        <Bar dataKey={dataKey} fill={barColor} maxBarSize={36} radius={[2, 2, 0, 0]} isAnimationActive={false} />
      </BarChart>
    </ResponsiveContainer>
  );
}
