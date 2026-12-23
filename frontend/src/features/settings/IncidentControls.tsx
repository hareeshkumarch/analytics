"use client";

import { dropPrefix } from "@/lib/scan";
import React, { useEffect, useId, useState } from "react";
import { Icon } from "@/components/Icon";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiFetch, errorMessage } from "@/lib/api/client";
import { Badge, Notice, Skeleton, Spinner, btnSm, cardCls, cx, inputCls, sectionTitleCls, textBtnCls } from "@/components/ui";
import { providerLabel } from "@/lib/workspace";
import type { OpsSwitchListOut, OpsSwitchOut, SetOpsSwitchRequest } from "@/lib/api/types";

const KEY = ["ops-switches"];
const REASON_CHARS = 500;
const RUNS_SWITCH = "runs";
const RESUME_REASON = "Resumed in Settings";

export const providerSwitchId = (providerId: string) => `provider:${providerId}`;

function switchLabel(id: string): string {
  return id === RUNS_SWITCH ? "New questions" : providerLabel(dropPrefix(id, "provider:"));
}

export function useOpsSwitches() {
  return useQuery({ queryKey: KEY, queryFn: () => apiFetch<OpsSwitchListOut>("/ops/switches") });
}

export function PauseControl({ switchId, data }: { switchId: string; data: OpsSwitchListOut }) {
  const qc = useQueryClient();
  const id = useId();
  const [editing, setEditing] = useState(false);
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const current = data.switches.find((s) => s.switch_id === switchId && s.paused);
  const label = switchLabel(switchId);
  const mutation = useMutation({
    mutationFn: (body: SetOpsSwitchRequest) =>
      apiFetch<OpsSwitchOut>(`/ops/switches/${encodeURIComponent(switchId)}`, { method: "PUT", body: JSON.stringify(body) }),
    onSuccess: () => {
      setReason("");
      setEditing(false);
      qc.invalidateQueries({ queryKey: KEY });
    },
    onError: (err) => setError(errorMessage(err, "Couldn't change the switch.")),
  });

  function submit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    if (!reason.trim()) {
      setError("Add a short reason so others know why.");
      return;
    }
    mutation.mutate({ paused: true, reason: reason.trim() });
  }

  // Resuming is undoing a pause, so it takes one click; the history still records it.
  function resume() {
    setError(null);
    mutation.mutate({ paused: false, reason: RESUME_REASON });
  }

  if (!editing) {
    return (
      <span className="inline-flex flex-col items-end gap-1">
        <span className="inline-flex flex-wrap items-center justify-end gap-2">
          {current && (
            <Badge tone="warn" dot>
              Paused
            </Badge>
          )}
          <button
            type="button"
            className={btnSm.secondary}
            disabled={mutation.isPending}
            onClick={() => (current ? resume() : setEditing(true))}
          >
            {mutation.isPending && <Spinner />}
            {current ? "Resume" : "Pause"}
            <span className="sr-only"> {label}</span>
          </button>
        </span>
        {error && <p className="text-xs text-err">{error}</p>}
      </span>
    );
  }

  return (
    <form onSubmit={submit} className="flex w-full min-w-[200px] max-w-[260px] flex-col gap-2 text-left">
      <label htmlFor={`${id}-reason`} className="text-sm font-medium text-ink">
        Why pause {switchId === RUNS_SWITCH ? "new questions" : label}?
      </label>
      <input
        id={`${id}-reason`}
        className={inputCls}
        value={reason}
        maxLength={REASON_CHARS}
        placeholder={switchId === RUNS_SWITCH ? "e.g. Updating our data" : `e.g. ${label} is having an outage`}
        onChange={(e) => setReason(e.target.value)}
        // eslint-disable-next-line jsx-a11y/no-autofocus -- the field appears in response to the user's click
        autoFocus
      />
      <span className="flex flex-wrap gap-2">
        <button type="submit" className={btnSm.primary} disabled={mutation.isPending}>
          {mutation.isPending && <Spinner />}
          Pause
        </button>
        <button
          type="button"
          className={btnSm.secondary}
          onClick={() => {
            setEditing(false);
            setError(null);
          }}
        >
          Cancel
        </button>
      </span>
      {error && <p className="text-xs text-err">{error}</p>}
    </form>
  );
}

/**
 * The "Advanced" section of Settings, folded by default: switches for an outage or incident. Pause every new question,
 * or pause one provider so its models are skipped. A pause needs a reason; every change is kept in the history. It opens
 * by itself while anything is paused, so a pause is never hidden, and stays open after a resume.
 */
export function IncidentControls() {
  const id = useId();
  const query = useOpsSwitches();
  const runsPaused = query.data?.switches.find((s) => s.switch_id === RUNS_SWITCH && s.paused);
  const providerSwitches = (query.data?.available ?? []).filter((s) => s.startsWith("provider:"));
  const pausedCount = (query.data?.switches ?? []).filter((s) => s.paused).length;
  const [open, setOpen] = useState(false);
  useEffect(() => {
    if (pausedCount > 0) setOpen(true);
  }, [pausedCount]);

  return (
    <section aria-labelledby={`${id}-title`} className={cx(cardCls, "p-5 sm:p-6")}>
      <details open={open} onToggle={(e) => setOpen(e.currentTarget.open)} className="group">
        <summary className="flex min-h-[40px] cursor-pointer list-none items-center justify-between gap-3 [&::-webkit-details-marker]:hidden">
          <span>
            <h2 id={`${id}-title`} className={sectionTitleCls}>
              Advanced
            </h2>
            <span className="mt-1 block text-sm text-secondary">
              Pause questions or a provider during an outage. Most people never need this.
            </span>
          </span>
          <span className="flex shrink-0 items-center gap-2">
            {runsPaused ? (
              <Badge tone="warn" dot>
                Questions paused
              </Badge>
            ) : (
              pausedCount > 0 && (
                <Badge tone="warn" dot>
                  {pausedCount === 1 ? "1 provider paused" : `${pausedCount} providers paused`}
                </Badge>
              )
            )}
            <Icon name="chevron-down" className="h-4 w-4 text-secondary transition-transform group-open:rotate-180" />
          </span>
        </summary>
        <div className="mt-4 space-y-4">
          {query.isLoading && <Skeleton className="h-16" />}
          {query.data?.available.includes(RUNS_SWITCH) && (
            <div className="flex flex-wrap items-start justify-between gap-3 rounded-lg border border-border px-3.5 py-3 text-sm">
              <div className="min-w-0">
                <span className="font-medium text-ink">Pause new questions</span>
                <p className="mt-0.5 text-xs text-secondary">
                  {runsPaused ? runsPaused.reason : "New questions and dashboard re-runs wait until you resume. Answers already running finish."}
                </p>
              </div>
              <PauseControl switchId={RUNS_SWITCH} data={query.data} />
            </div>
          )}
          {query.data && providerSwitches.length > 0 && (
            <div className="rounded-lg border border-border text-sm">
              <div className="px-3.5 pt-3">
                <span className="font-medium text-ink">Pause a provider</span>
                <p className="mt-0.5 text-xs text-secondary">Its models are skipped and the next available model is used instead.</p>
              </div>
              <ul aria-label="Provider pause switches" className="mt-2 divide-y divide-border">
                {providerSwitches.map((switchId) => {
                  const paused = query.data.switches.find((s) => s.switch_id === switchId && s.paused);
                  return (
                    <li key={switchId} className="flex flex-wrap items-center justify-between gap-2 px-3.5 py-2.5">
                      <span className="min-w-0">
                        <span className="text-ink">{switchLabel(switchId)}</span>
                        {paused && <span className="block text-xs text-secondary">{paused.reason}</span>}
                      </span>
                      <PauseControl switchId={switchId} data={query.data} />
                    </li>
                  );
                })}
              </ul>
            </div>
          )}
          {query.data && query.data.history.length > 0 && (
            <details className="text-xs text-secondary">
              <summary className={cx(textBtnCls, "list-none [&::-webkit-details-marker]:hidden")}>Recent changes</summary>
              <ul className="mt-2 space-y-1">
                {query.data.history.slice(0, 10).map((h, i) => (
                  <li key={`${h.switch_id}-${h.changed_at}-${i}`}>
                    {new Date(h.changed_at).toLocaleString()} · {switchLabel(h.switch_id)} {h.paused ? `paused: ${h.reason}` : h.reason === RESUME_REASON ? "resumed" : `resumed: ${h.reason}`}
                  </li>
                ))}
              </ul>
            </details>
          )}
          {query.error && (
            <Notice tone="err" title="Couldn't load these switches">
              {errorMessage(query.error)}
            </Notice>
          )}
        </div>
      </details>
    </section>
  );
}
