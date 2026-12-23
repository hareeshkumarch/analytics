"use client";

import React from "react";
import { Area, AreaChart, Bar, BarChart, CartesianGrid, Line, LineChart, Rectangle, type RectangleProps, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { AnswerChart, DateLabels, NumberFormats } from "@/components/AnswerCharts";
import { niceTicks, tickDomain } from "@/lib/chart";
import { useChartTheme } from "@/lib/theme";

const AXIS_LABEL_CHARS = 24;

export type ChartLook = "auto" | "bar" | "line" | "area";

/** A bar whose value is a real zero is drawn as a 2px line, so it isn't mistaken for a day with no data (left empty). */
function ZeroAwareBar(props: unknown) {
  const bar = props as RectangleProps & { value?: unknown };
  if (bar.value !== 0) return <Rectangle {...bar} />;
  return <rect x={bar.x} y={(bar.y ?? 0) - 2} width={bar.width} height={2} fill={bar.fill} />;
}

const shortLabel = (value: unknown) => {
  const text = String(value ?? "");
  return text.length > AXIS_LABEL_CHARS ? `${text.slice(0, AXIS_LABEL_CHARS - 1)}…` : text;
};

export function ChartPlot({
  chart,
  data,
  keys,
  names,
  colors,
  formats,
  dates,
  points,
  look = "auto",
}: {
  chart: AnswerChart;
  data: Record<string, string | number | null>[];
  keys: string[];
  names: Record<string, string>;
  colors: string[];
  formats: NumberFormats;
  dates: DateLabels | null;
  /** How many points the answer has, before missing days were added. */
  points: number;
  look?: ChartLook;
}) {
  const { grid: gridColor, axis: axisColor, tooltip } = useChartTheme();
  const colorFor = (idx: number) => colors[Math.min(idx, colors.length - 1)];
  const values = data.flatMap((p) => keys.map((k) => p[k])).filter((v): v is number => typeof v === "number");
  const ticks = niceTicks(values);
  // A handful of separate days reads better as bars: a line implies a continuous trend between them.
  const shape = look !== "auto" ? look : chart.chart_type === "line" && points > 7 ? "line" : "bar";
  const asLine = shape !== "bar";
  const axes = [
    <CartesianGrid key="grid" stroke={gridColor} vertical={false} />,
    <XAxis
      key="x"
      dataKey="label"
      stroke={axisColor}
      fontSize={12}
      tickLine={false}
      axisLine={false}
      minTickGap={12}
      interval="preserveStartEnd"
      padding={asLine ? { left: 12, right: 12 } : undefined}
      tickFormatter={dates ? (v) => dates.tick(String(v)) : shortLabel}
    />,
    <YAxis
      key="y"
      stroke={axisColor}
      fontSize={12}
      tickLine={false}
      axisLine={false}
      width={56}
      interval={0}
      ticks={ticks}
      domain={tickDomain(ticks, values)}
      tickFormatter={(v) => formats.axis.format(Number(v))}
    />,
    <Tooltip
      key="tip"
      {...tooltip}
      cursor={asLine ? { stroke: gridColor } : { fill: gridColor, fillOpacity: 0.45 }}
      labelFormatter={(label) => (dates ? dates.full(String(label)) : String(label))}
      formatter={(value, key) => [value === null ? "—" : formats.value.format(Number(value)), names[String(key)] ?? String(key)]}
    />,
  ];

  return (
    <ResponsiveContainer width="100%" height="100%">
      {shape === "area" ? (
        <AreaChart data={data} margin={{ top: 4, right: 8, bottom: 0, left: 0 }}>
          {axes}
          {keys.map((key, i) => (
            <Area key={key} dataKey={key} stroke={colorFor(i)} fill={colorFor(i)} fillOpacity={0.18} strokeWidth={2} isAnimationActive={false} />
          ))}
        </AreaChart>
      ) : asLine ? (
        <LineChart data={data} margin={{ top: 4, right: 8, bottom: 0, left: 0 }}>
          {axes}
          {keys.map((key, i) => (
            <Line key={key} dataKey={key} stroke={colorFor(i)} strokeWidth={2} dot={data.length <= 24} isAnimationActive={false} />
          ))}
        </LineChart>
      ) : (
        <BarChart data={data} margin={{ top: 4, right: 4, bottom: 0, left: 0 }} barCategoryGap={chart.chart_type === "histogram" ? 1 : "20%"}>
          {axes}
          {keys.map((key, i) => (
            <Bar key={key} dataKey={key} fill={colorFor(i)} radius={[2, 2, 0, 0]} shape={ZeroAwareBar} maxBarSize={chart.chart_type === "histogram" ? undefined : 36} isAnimationActive={false} />
          ))}
        </BarChart>
      )}
    </ResponsiveContainer>
  );
}
