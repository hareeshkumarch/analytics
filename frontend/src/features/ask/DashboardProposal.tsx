"use client";

import React, { useId, useState } from "react";
import Link from "next/link";
import { AnswerCharts } from "@/components/AnswerCharts";
import { Notice, btn, inputCls } from "@/components/ui";
import type { ProposedCard, ProposedDashboard } from "@/features/ask/askTypes";
import { apiFetch, errorMessage } from "@/lib/api/client";
import { MAX_DASHBOARD_NAME_CHARS, dashboardHref, useReloadDashboards } from "@/lib/api/dashboards";
import type { DashboardOut } from "@/lib/api/types";
import { toast } from "@/lib/toast";
import { useWorkspace } from "@/lib/workspace";

function whatItShows(card: ProposedCard): string {
  if (card.shows === "figure") return card.value ?? "A figure";
  return `${card.shows === "chart" ? "Chart" : "Table"} of ${card.rows ?? 0} rows`;
}

/** A dashboard an answer laid out: the person names it, leaves out cards they don't want, and creates it. */
export function DashboardProposal({ proposal, runId }: { proposal: ProposedDashboard; runId: string }) {
  const ws = useWorkspace();
  const reload = useReloadDashboards();
  const nameId = useId();
  const [name, setName] = useState(proposal.name);
  const [left, setLeft] = useState<Set<string>>(() => new Set());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [created, setCreated] = useState<DashboardOut | null>(null);
  const kept = proposal.cards.filter((card) => !left.has(card.part));
  const cleanName = name.trim();

  async function create() {
    setBusy(true);
    setError(null);
    try {
      const made = await apiFetch<DashboardOut>(ws.path("/dashboards"), {
        method: "POST",
        body: JSON.stringify({ name: cleanName, from_answer: { run_id: runId, cards: kept.map(({ part, title }) => ({ part, title })) } }),
      });
      setCreated(made);
      toast(`Dashboard “${made.name}” created.`);
      await reload();
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  if (created) {
    return (
      <Notice tone="ok" title={`Dashboard “${created.name}” created with ${kept.length} ${kept.length === 1 ? "card" : "cards"}`}>
        <Link href={dashboardHref(created)} className={btn.secondary}>
          Open {created.name}
        </Link>
      </Notice>
    );
  }

  return (
    <section aria-label="Proposed dashboard" className="space-y-3 rounded-xl border border-border p-4">
      <div className="space-y-1">
        <h3 className="text-sm font-medium text-ink">Proposed dashboard</h3>
        <p className="text-xs text-secondary">Nothing is saved until you create it. Untick a card to leave it out.</p>
      </div>
      <label htmlFor={nameId} className="block text-xs text-secondary">
        Name
      </label>
      <input id={nameId} className={inputCls} value={name} maxLength={MAX_DASHBOARD_NAME_CHARS} onChange={(e) => setName(e.target.value)} />
      <ul aria-label="Cards" className="grid gap-3 sm:grid-cols-2">
        {proposal.cards.map((card) => {
          const keep = !left.has(card.part);
          return (
            <li key={card.part} className={keep ? "space-y-2 rounded-lg bg-ink/[0.04] p-3" : "space-y-2 rounded-lg p-3 opacity-60"}>
              <label className="flex items-start gap-2 text-sm text-ink">
                <input
                  type="checkbox"
                  className="mt-1"
                  checked={keep}
                  onChange={() =>
                    setLeft((before) => {
                      const next = new Set(before);
                      if (keep) next.add(card.part);
                      else next.delete(card.part);
                      return next;
                    })
                  }
                />
                <span className="min-w-0">
                  <span className="block font-medium">{card.title}</span>
                  <span className="block text-xs text-secondary">{whatItShows(card)}</span>
                </span>
              </label>
              {keep && card.chart && <AnswerCharts charts={[card.chart]} small contextTitle={card.title} />}
            </li>
          );
        })}
      </ul>
      {error && (
        <Notice tone="err" title="Couldn't create the dashboard">
          {error}
        </Notice>
      )}
      <button type="button" className={btn.primary} disabled={busy || !kept.length || !cleanName} onClick={() => void create()}>
        {busy ? "Creating…" : `Create dashboard with ${kept.length} ${kept.length === 1 ? "card" : "cards"}`}
      </button>
    </section>
  );
}
