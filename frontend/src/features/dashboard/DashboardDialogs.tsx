"use client";

import React, { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { apiFetch, errorMessage } from "@/lib/api/client";
import { MAX_DASHBOARD_NAME_CHARS, dashboardPath, useReloadDashboards } from "@/lib/api/dashboards";
import type {
  CreateDashboardRequest,
  DashboardOut,
  DashboardSummaryOut,
  DashboardVersionListOut,
  PinOut,
  RestoreVersionRequest,
  UpdateDashboardRequest,
  UpdatePinRequest,
} from "@/lib/api/types";
import { toast } from "@/lib/toast";
import { useWorkspace } from "@/lib/workspace";
import { Modal, ModalActions } from "@/components/Modal";
import { RichSelect } from "@/components/RichSelect";
import { SafeMarkdown } from "@/components/SafeMarkdown";
import { Notice, SkeletonRows, Spinner, btn, dangerConfirmBtnCls, inputCls } from "@/components/ui";

export type NameMode = "new" | "rename" | "duplicate";

const MAX_DESCRIPTION_CHARS = 500;
const MAX_TEXT_CARD_CHARS = 4000;

export const cardCount = (count: number): string => `${count} card${count === 1 ? "" : "s"}`;

function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function run(action: () => Promise<void>, failure: string) {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (err) {
      setError(errorMessage(err, failure));
      setBusy(false);
    }
  }
  return { busy, error, run };
}

const NAME_COPY: Record<NameMode, { title: string; submit: string; done: (name: string) => string }> = {
  new: { title: "New dashboard", submit: "Create dashboard", done: (name) => `Created “${name}”.` },
  rename: { title: "Rename dashboard", submit: "Save", done: () => "Dashboard renamed." },
  duplicate: { title: "Duplicate dashboard", submit: "Duplicate", done: (name) => `Created “${name}”.` },
};

function NameForm({
  mode,
  dashboard,
  onClose,
  onSaved,
}: {
  mode: NameMode;
  dashboard: DashboardOut | null;
  onClose: () => void;
  onSaved: (saved: DashboardSummaryOut) => void;
}) {
  const ws = useWorkspace();
  const reload = useReloadDashboards();
  const { busy, error, run } = useAction();
  const [name, setName] = useState(mode === "new" ? "" : mode === "duplicate" ? `${dashboard?.name ?? "Dashboard"} copy` : dashboard?.name ?? "");
  const [description, setDescription] = useState(mode === "rename" ? dashboard?.description ?? "" : "");
  const nameRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    nameRef.current?.focus();
    nameRef.current?.select();
  }, []);

  const save = () =>
    run(async () => {
      const clean = name.trim();
      const saved =
        mode === "rename" && dashboard
          ? await apiFetch<DashboardSummaryOut>(ws.path(dashboardPath(dashboard.dashboard_id)), {
              method: "PATCH",
              body: JSON.stringify({ name: clean, description: description.trim() } satisfies UpdateDashboardRequest),
            })
          : await apiFetch<DashboardSummaryOut>(ws.path("/dashboards"), {
              method: "POST",
              body: JSON.stringify({
                name: clean,
                description: description.trim(),
                ...(mode === "duplicate" && dashboard ? { copy_of: dashboard.dashboard_id } : {}),
              } satisfies CreateDashboardRequest),
            });
      toast(NAME_COPY[mode].done(clean));
      await reload();
      onSaved(saved);
      onClose();
    }, "Couldn't save this dashboard.");

  return (
    <form
      noValidate
      className="mt-4 space-y-4"
      onSubmit={(e) => {
        e.preventDefault();
        if (name.trim() && !busy) void save();
      }}
    >
      <label className="block text-sm font-medium text-body">
        Name
        <input
          ref={nameRef}
          value={name}
          maxLength={MAX_DASHBOARD_NAME_CHARS}
          placeholder="e.g. Weekly sales"
          aria-invalid={Boolean(error)}
          onChange={(e) => setName(e.target.value)}
          className={`${inputCls} mt-1.5 font-normal`}
        />
      </label>
      {mode !== "duplicate" && (
        <label className="block text-sm font-medium text-body">
          Description <span className="font-normal text-secondary">(optional)</span>
          <input
            value={description}
            maxLength={MAX_DESCRIPTION_CHARS}
            placeholder="What it is for, and who reads it"
            onChange={(e) => setDescription(e.target.value)}
            className={`${inputCls} mt-1.5 font-normal`}
          />
        </label>
      )}
      {error && <Notice tone="err" title={error} />}
      <ModalActions>
        <button type="button" className={btn.secondary} onClick={onClose} disabled={busy}>
          Cancel
        </button>
        <button type="submit" className={btn.primary} disabled={busy || !name.trim()}>
          {busy && <Spinner />}
          {NAME_COPY[mode].submit}
        </button>
      </ModalActions>
    </form>
  );
}

export function DashboardNameDialog({
  mode,
  dashboard,
  onClose,
  onSaved,
}: {
  mode: NameMode | null;
  dashboard: DashboardOut | null;
  onClose: () => void;
  onSaved: (saved: DashboardSummaryOut) => void;
}) {
  return (
    <Modal
      open={mode !== null}
      title={mode ? NAME_COPY[mode].title : ""}
      description={mode === "duplicate" ? "The copy gets its own cards and arrangement. Schedules that ask the AI stay with the original." : undefined}
      onClose={onClose}
    >
      {mode && <NameForm mode={mode} dashboard={dashboard} onClose={onClose} onSaved={onSaved} />}
    </Modal>
  );
}

export function DeleteDashboardDialog({
  open,
  dashboard,
  onClose,
  onDeleted,
}: {
  open: boolean;
  dashboard: DashboardOut;
  onClose: () => void;
  onDeleted: () => void;
}) {
  const ws = useWorkspace();
  const qc = useQueryClient();
  const { busy, error, run } = useAction();
  const remove = () =>
    run(async () => {
      await apiFetch(ws.path(dashboardPath(dashboard.dashboard_id)), { method: "DELETE" });
      toast(`Deleted “${dashboard.name}”.`);
      onDeleted();
      void qc.invalidateQueries({ queryKey: ["pins", ws.id], refetchType: "none" });
      await qc.invalidateQueries({ queryKey: ["dashboards", ws.id] });
    }, "Couldn't delete this dashboard.");
  return (
    <Modal
      open={open}
      title={`Delete “${dashboard.name}”?`}
      description={
        dashboard.card_count > 0
          ? `Its ${cardCount(dashboard.card_count)} and their schedules go with it. The answers stay in Ask.`
          : "It has no cards on it."
      }
      onClose={onClose}
    >
      {error && <Notice tone="err" title={error} className="mt-4" />}
      <ModalActions>
        <button type="button" className={btn.secondary} onClick={onClose} disabled={busy}>
          Cancel
        </button>
        <button type="button" className={dangerConfirmBtnCls} onClick={() => void remove()} disabled={busy}>
          {busy && <Spinner />}
          Delete dashboard
        </button>
      </ModalActions>
    </Modal>
  );
}

function MoveForm({ pin, dashboards, onClose }: { pin: PinOut; dashboards: DashboardSummaryOut[]; onClose: () => void }) {
  const ws = useWorkspace();
  const reload = useReloadDashboards();
  const { busy, error, run } = useAction();
  const [target, setTarget] = useState(dashboards[0]?.dashboard_id ?? "");
  const move = () =>
    run(async () => {
      await apiFetch(ws.path(`/pins/${encodeURIComponent(pin.pin_id)}`), {
        method: "PATCH",
        body: JSON.stringify({ dashboard_id: target } satisfies UpdatePinRequest),
      });
      toast(`Moved to “${dashboards.find((d) => d.dashboard_id === target)?.name}”.`);
      onClose();
      await reload();
    }, "Couldn't move this card.");
  return (
    <div className="mt-4">
      <RichSelect
        label="Dashboard"
        value={target}
        options={dashboards.map((d) => ({ value: d.dashboard_id, label: d.name, sublabel: cardCount(d.card_count) }))}
        searchable={dashboards.length > 8}
        onChange={setTarget}
      />
      {error && <Notice tone="err" title={error} className="mt-4" />}
      <ModalActions>
        <button type="button" className={btn.secondary} onClick={onClose} disabled={busy}>
          Cancel
        </button>
        <button type="button" className={btn.primary} onClick={() => void move()} disabled={busy || !target}>
          {busy && <Spinner />}
          Move card
        </button>
      </ModalActions>
    </div>
  );
}

export function MovePinDialog({
  open,
  pin,
  dashboards,
  onClose,
}: {
  open: boolean;
  pin: PinOut;
  dashboards: DashboardSummaryOut[];
  onClose: () => void;
}) {
  return (
    <Modal open={open} title="Move to another dashboard" description={`“${pin.title}” keeps its schedule, alert and figures.`} onClose={onClose}>
      <MoveForm pin={pin} dashboards={dashboards} onClose={onClose} />
    </Modal>
  );
}

function History({ dashboard, onRestored }: { dashboard: DashboardOut; onRestored: () => void }) {
  const ws = useWorkspace();
  const reload = useReloadDashboards();
  const { busy, error, run } = useAction();
  const versions = useQuery({
    queryKey: ["dashboard-versions", ws.id, dashboard.dashboard_id],
    queryFn: () => apiFetch<DashboardVersionListOut>(ws.path(`${dashboardPath(dashboard.dashboard_id)}/versions`)),
    staleTime: 0,
  });
  const restore = (version: number, when: string) =>
    run(async () => {
      await apiFetch(ws.path(`${dashboardPath(dashboard.dashboard_id)}/versions/${version}/restore`), {
        method: "POST",
        body: JSON.stringify({ layout_version: dashboard.layout_version } satisfies RestoreVersionRequest),
      });
      toast(`Back to how it looked on ${when}.`);
      onRestored();
      await reload();
    }, "Couldn't restore this version.");
  const list = versions.data?.versions ?? [];
  return (
    <div className="mt-4 space-y-3">
      {(error || versions.error) && <Notice tone="err" title={error ?? errorMessage(versions.error, "Couldn't load the earlier versions.")} />}
      {versions.isLoading && <SkeletonRows rows={3} />}
      {versions.isSuccess && list.length === 0 && (
        <p className="text-base text-body">No earlier versions yet. Each time you save a new arrangement, the one before it is kept here.</p>
      )}
      {list.length > 0 && (
        <ul className="-mx-2 max-h-[50vh] divide-y divide-border overflow-y-auto">
          {list.map(({ version, saved_at, card_count }) => {
            const when = new Date(saved_at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
            return (
              <li key={version} className="flex items-center justify-between gap-3 px-2 py-2">
                <span className="min-w-0 text-base text-ink">
                  {when}
                  <span className="block text-sm text-secondary">{cardCount(card_count)}</span>
                </span>
                <button type="button" className={btn.secondary} disabled={busy} aria-label={`Restore the version of ${when}`} onClick={() => void restore(version, when)}>
                  Restore
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

export function HistoryDialog({ open, dashboard, onClose }: { open: boolean; dashboard: DashboardOut; onClose: () => void }) {
  return (
    <Modal
      open={open}
      title="Earlier versions"
      description="Restoring one brings back its arrangement and the cards taken off since. The current one is kept here too."
      onClose={onClose}
    >
      <History dashboard={dashboard} onRestored={onClose} />
      <ModalActions>
        <button type="button" className={btn.secondary} onClick={onClose}>
          Close
        </button>
      </ModalActions>
    </Modal>
  );
}

function TextForm({ text, onSave, onClose }: { text: string; onSave: (text: string) => void; onClose: () => void }) {
  const [value, setValue] = useState(text);
  return (
    <form
      className="mt-4"
      onSubmit={(e) => {
        e.preventDefault();
        if (value.trim()) onSave(value.trim());
      }}
    >
      <label className="block text-sm font-medium text-body">
        Text
        <textarea
          value={value}
          rows={7}
          maxLength={MAX_TEXT_CARD_CHARS}
          placeholder={"## How to read this\n\nWhat these figures cover, and what to do when one looks off."}
          onChange={(e) => setValue(e.target.value)}
          className={`${inputCls} mt-1.5 resize-y py-2 font-normal leading-relaxed`}
        />
      </label>
      <p className="mt-1.5 text-xs text-secondary">Start a line with ## for a heading or - for a list, and put ** around words to make them bold.</p>
      {value.trim() && (
        <div role="group" aria-label="Preview" className="mt-4 max-h-[28vh] overflow-y-auto rounded-lg border border-border bg-surface p-4">
          <SafeMarkdown content={value} />
        </div>
      )}
      <ModalActions>
        <button type="button" className={btn.secondary} onClick={onClose}>
          Cancel
        </button>
        <button type="submit" className={btn.primary} disabled={!value.trim()}>
          {text ? "Update text" : "Add text card"}
        </button>
      </ModalActions>
    </form>
  );
}

export function TextCardDialog({ text, onSave, onClose }: { text: string | null; onSave: (text: string) => void; onClose: () => void }) {
  return (
    <Modal open={text !== null} title={text ? "Edit text card" : "New text card"} onClose={onClose} className="w-[min(92vw,560px)]">
      {text !== null && <TextForm text={text} onSave={onSave} onClose={onClose} />}
    </Modal>
  );
}
