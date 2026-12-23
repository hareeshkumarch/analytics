"use client";

import React, { useState } from "react";
import { apiFetch } from "@/lib/api/client";
import { MAX_DASHBOARD_NAME_CHARS, useDashboards, useReloadDashboards } from "@/lib/api/dashboards";
import type { ChartOut, CreateDashboardRequest, CreatePinRequest, DashboardSummaryOut, PinOut } from "@/lib/api/types";
import { useUiStore } from "@/lib/store";
import { toast } from "@/lib/toast";
import { useAction } from "@/lib/useAction";
import { useHealth, useWorkspace } from "@/lib/workspace";
import { Modal, ModalActions } from "@/components/Modal";
import { RichSelect, type RichOption } from "@/components/RichSelect";
import { Notice, Spinner, btn, inputCls } from "@/components/ui";
import { cardCount } from "@/features/dashboard/DashboardDialogs";

export type PinRef = Pick<PinOut, "run_id" | "part" | "dashboard_id">;

export interface PinTarget {
  runId: string;
  question: string;
  charts: ChartOut[];
  part: string | null;
}

const WHOLE = "whole";
const EACH = "each";
const NEW = "new";

export function pinTitle(title: string, maxChars: number | undefined): string {
  return title.trim().slice(0, maxChars) || "Pinned answer";
}

function PinForm({ target, pins, onClose }: { target: PinTarget; pins: PinRef[]; onClose: () => void }) {
  const ws = useWorkspace();
  const reload = useReloadDashboards();
  const dashboards = useDashboards();
  const maxTitleChars = useHealth().data?.input_limits?.max_pin_title_chars;
  const { lastPinnedTo, setLastPinnedTo } = useUiStore();
  const { busy, error, run } = useAction();
  const charts = target.charts.filter((chart, i, all) => all.findIndex((other) => other.evidence_id === chart.evidence_id) === i);
  const first = dashboards.find((d) => d.dashboard_id === lastPinnedTo) ?? dashboards.find((d) => d.is_default) ?? dashboards[0];
  const [what, setWhat] = useState(target.part ?? WHOLE);
  const [chosen, setChosen] = useState<string | null>(null);
  const [name, setName] = useState("");
  const where = chosen ?? first?.dashboard_id ?? NEW;

  const parts = what === EACH ? charts.map((chart) => chart.evidence_id) : [what === WHOLE ? null : what];
  const already = new Set(pins.filter((pin) => pin.run_id === target.runId && pin.dashboard_id === where).map((pin) => pin.part ?? null));
  const missing = parts.filter((part) => !already.has(part));
  const place = dashboards.find((d) => d.dashboard_id === where)?.name;

  const options: RichOption[] = [
    { value: WHOLE, label: "The whole answer", sublabel: "Its figure, text and charts on one card" },
    ...(charts.length > 1 ? [{ value: EACH, label: "Each chart as its own card", sublabel: cardCount(charts.length) }] : []),
    ...charts.map((chart) => ({ value: chart.evidence_id, label: chart.title, sublabel: "Only this chart" })),
  ];
  const places: RichOption[] = [
    ...dashboards.map((d) => ({ value: d.dashboard_id, label: d.name, sublabel: cardCount(d.card_count) })),
    { value: NEW, label: "New dashboard…", sublabel: "Name it here" },
  ];

  const pin = () =>
    run(async () => {
      const created =
        where === NEW
          ? await apiFetch<DashboardSummaryOut>(ws.path("/dashboards"), {
              method: "POST",
              body: JSON.stringify({ name: name.trim() } satisfies CreateDashboardRequest),
            })
          : null;
      const dashboardId = created?.dashboard_id ?? where;
      if (created) {
        await reload();
        setChosen(dashboardId);
      }
      const newestFirst = [...missing].reverse();
      for (const part of newestFirst) {
        const title = charts.find((chart) => chart.evidence_id === part)?.title ?? target.question;
        await apiFetch(ws.path("/pins"), {
          method: "POST",
          body: JSON.stringify({
            title: pinTitle(title, maxTitleChars),
            question_text: target.question,
            run_id: target.runId,
            dashboard_id: dashboardId,
            part,
          } satisfies CreatePinRequest),
        });
      }
      setLastPinnedTo(dashboardId);
      toast(missing.length > 1 ? `Pinned ${missing.length} charts to “${created?.name ?? place}”.` : `Pinned to “${created?.name ?? place}”.`);
      await reload();
      onClose();
    }, "Couldn't pin this.");

  return (
    <form
      noValidate
      className="mt-4 space-y-4"
      onSubmit={(e) => {
        e.preventDefault();
        if (!busy && missing.length > 0 && (where !== NEW || name.trim())) void pin();
      }}
    >
      {charts.length > 0 && <RichSelect label="What to pin" value={what} options={options} onChange={setWhat} />}
      <RichSelect label="Dashboard" value={where} options={places} searchable={places.length > 8} onChange={setChosen} />
      {where === NEW && (
        <label className="block text-sm font-medium text-body">
          Name
          <input
            value={name}
            maxLength={MAX_DASHBOARD_NAME_CHARS}
            placeholder="e.g. Weekly sales"
            onChange={(e) => setName(e.target.value)}
            className={`${inputCls} mt-1.5 font-normal`}
          />
        </label>
      )}
      {missing.length === 0 && <p className="text-sm text-body">Already on “{place}”.</p>}
      {error && <Notice tone="err" title={error} />}
      <ModalActions>
        <button type="button" className={btn.secondary} onClick={onClose} disabled={busy}>
          Cancel
        </button>
        <button type="submit" className={btn.primary} disabled={busy || missing.length === 0 || (where === NEW && !name.trim())}>
          {busy && <Spinner />}
          {where === NEW ? "Create and pin" : missing.length > 1 ? `Pin ${missing.length} cards` : "Pin"}
        </button>
      </ModalActions>
    </form>
  );
}

export function PinToDialog({ target, pins, onClose }: { target: PinTarget | null; pins: PinRef[]; onClose: () => void }) {
  return (
    <Modal open={target !== null} title={target?.part ? "Pin chart" : "Pin to a dashboard"} onClose={onClose}>
      {target && <PinForm target={target} pins={pins} onClose={onClose} />}
    </Modal>
  );
}
