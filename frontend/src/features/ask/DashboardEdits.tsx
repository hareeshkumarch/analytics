"use client";

import React, { useState } from "react";
import Link from "next/link";
import { Icon } from "@/components/Icon";
import { textBtnCls } from "@/components/ui";
import type { DashboardEdit } from "@/features/ask/askTypes";
import { dashboardHref, useDashboardEdits, useDashboards } from "@/lib/api/dashboards";
import { errorMessage } from "@/lib/api/client";
import { toast } from "@/lib/toast";

function EditLine({ edit }: { edit: DashboardEdit }) {
  const dashboards = useDashboards();
  const { state, undo } = useDashboardEdits(edit.dashboardId);
  const [busy, setBusy] = useState(false);
  const [undone, setUndone] = useState(false);
  const listed = dashboards.find((d) => d.dashboard_id === edit.dashboardId);
  const latest = state?.undo?.source === "assistant" && state.undo.summary === edit.change;

  async function takeBack() {
    setBusy(true);
    try {
      await undo();
      setUndone(true);
      toast(`Undid: ${edit.change}.`);
    } catch (error) {
      toast(`Couldn't undo it: ${errorMessage(error)}`);
    } finally {
      setBusy(false);
    }
  }

  return (
    <li className="flex flex-wrap items-baseline gap-x-2 gap-y-1 rounded-lg bg-ink/[0.04] px-3 py-2 text-sm text-body">
      <Icon name={undone ? "x" : "check"} className="h-3.5 w-3.5 shrink-0 self-center text-secondary" />
      <span className="min-w-0 flex-1">
        {undone ? "Undone on " : "Changed on "}
        {listed ? (
          <Link href={dashboardHref(listed)} className="font-medium text-ink underline decoration-border-strong underline-offset-4 hover:decoration-ink">
            {listed.name}
          </Link>
        ) : (
          <span className="font-medium text-ink">{edit.dashboardName}</span>
        )}
        : <span className={undone ? "line-through" : "text-ink"}>{edit.change}</span>
      </span>
      {latest && !undone && (
        <button type="button" className={textBtnCls} disabled={busy} aria-label={`Undo: ${edit.change}`} onClick={() => void takeBack()}>
          {busy ? "Undoing…" : "Undo"}
        </button>
      )}
    </li>
  );
}

export function DashboardEdits({ edits }: { edits: DashboardEdit[] }) {
  return (
    <ul aria-label="Dashboard changes" className="space-y-1.5">
      {edits.map((edit, at) => (
        <EditLine key={`${edit.dashboardId}-${at}`} edit={edit} />
      ))}
    </ul>
  );
}
