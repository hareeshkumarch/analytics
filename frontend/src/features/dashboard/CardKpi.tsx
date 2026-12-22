"use client";

import React from "react";
import dynamic from "next/dynamic";
import type { CardKpiOut } from "@/lib/api/types";
import { Icon, type IconName } from "@/components/Icon";
import { Skeleton, cx, textBtnCls } from "@/components/ui";
import { FigureButton, type OpenFigure } from "@/features/dashboard/CardFigures";
import { comparedPeriods, trendSpan, trendSummary } from "@/features/dashboard/cards";

const Sparkline = dynamic(() => import("@/components/Sparkline").then((m) => m.Sparkline), {
  ssr: false,
  loading: () => <Skeleton className="h-full w-full" />,
});

type Change = NonNullable<CardKpiOut["change"]>;

const ARROWS: Record<Change["direction"], { icon: IconName; said: string } | null> = {
  up: { icon: "arrow-up", said: "Up" },
  new: { icon: "arrow-up", said: "" },
  down: { icon: "arrow-down", said: "Down" },
  flat: null,
};
const TONES: Record<Change["tone"], { text: string; than: string }> = {
  good: { text: "text-ok", than: "better than" },
  bad: { text: "text-err", than: "worse than" },
  neutral: { text: "text-ink", than: "from" },
};

function ChangeLine({ kpi, change, onOpen }: { kpi: CardKpiOut; change: Change; onOpen: OpenFigure }) {
  const { previous } = kpi;
  if (!previous) return null;
  const arrow = ARROWS[change.direction];
  const tone = TONES[change.tone];
  const amount = kpi.is_change ? kpi.text : { up: change.text, down: change.text, new: "New", flat: null }[change.direction];
  const than = { up: tone.than, down: tone.than, new: "up from", flat: amount ? "about the same as" : "About the same as" }[change.direction];
  return (
    <p className="text-base text-body" title={kpi.summary}>
      {amount && (
        <span className={cx("font-medium tabular-nums", tone.text)}>
          {arrow && <Icon name={arrow.icon} className="-mt-0.5 mr-1 inline h-3.5 w-3.5" strokeWidth={2.5} />}
          {arrow?.said && <span className="sr-only">{arrow.said} </span>}
          {amount}
        </span>
      )}{" "}
      {than}{" "}
      <FigureButton
        figure={previous}
        label={`${kpi.label} · ${previous.period}`}
        className="font-medium tabular-nums text-ink"
        onOpen={onOpen}
      />
    </p>
  );
}

export function CardKpi({ kpi, withTrend, onOpen }: { kpi: CardKpiOut; withTrend: boolean; onOpen: OpenFigure }) {
  const { change, note, trend } = kpi;
  return (
    <div className="space-y-1">
      {change && <ChangeLine kpi={kpi} change={change} onOpen={onOpen} />}
      <p className="text-sm leading-relaxed text-secondary">
        {kpi.label} · {comparedPeriods(kpi)}
      </p>
      {note && <p className="text-xs leading-relaxed text-secondary">{note}</p>}
      {withTrend && trend && (
        <figure className="pt-1">
          <div className="h-12" role="img" aria-label={trendSummary(kpi, trend)}>
            <Sparkline points={trend.points} name={kpi.label} />
          </div>
          <figcaption>
            <button
              type="button"
              className={textBtnCls}
              title="Show the query and rows behind this line"
              onClick={() => onOpen(trend.evidence_id, `${kpi.label} by ${trend.grain}, ${trendSpan(trend)}`)}
            >
              By {trend.grain}, {trendSpan(trend)}
            </button>
          </figcaption>
        </figure>
      )}
    </div>
  );
}
