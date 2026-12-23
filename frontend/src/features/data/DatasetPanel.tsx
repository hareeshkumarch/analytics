"use client";

import React, { useEffect, useId, useRef, useState } from "react";
import Link from "next/link";
import { useQueryClient } from "@tanstack/react-query";
import { ConnectorLogo, logoIdForFamily } from "@/components/ConnectorLogo";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { HScroll } from "@/components/HScroll";
import { RichSelect } from "@/components/RichSelect";
import { Icon } from "@/components/Icon";
import { Notice, Spinner, btn, cardCls, coarseTallCls, cx, dangerConfirmBtnCls } from "@/components/ui";
import { ApiError, errorMessage } from "@/lib/api/client";
import { useSemantics } from "@/lib/api/semantics";
import { deleteSnapshot } from "@/lib/api/snapshots";
import { familyLabel } from "@/lib/connectors";
import { SnapshotSummary, dataThrough, datasetLabel, formatBytes, relativeTime, useWorkspace } from "@/lib/workspace";
import { DefinitionsTab } from "@/features/data/DefinitionsTab";
import { DiagnosticsTab } from "@/features/data/DiagnosticsTab";
import { NotesTab } from "@/features/data/NotesTab";
import { PreviewTab } from "@/features/data/PreviewTab";
import { ProfileTab } from "@/features/data/ProfileTab";
import { VersionsTab } from "@/features/data/VersionsTab";

// In the words of someone who wants to see their data and what Ask can count, not how the import works.
const TABS = [
  { id: "preview", label: "Your data" },
  { id: "definitions", label: "What Ask can count" },
  { id: "profile", label: "Columns" },
  { id: "notes", label: "Notes" },
  { id: "details", label: "Details" },
] as const;

export type DatasetTab = (typeof TABS)[number]["id"];

/** Reads a tab from a link, including the older "versions" and "diagnostics" tabs that now live under Details. */
export function datasetTabFromParam(value: string | null): DatasetTab | null {
  if (value === "versions" || value === "diagnostics") return "details";
  return TABS.some((t) => t.id === value) ? (value as DatasetTab) : null;
}

/** An approved dataset opens on its data; one still waiting for approval opens where it gets approved. */
export function defaultDatasetTab(approved: boolean): DatasetTab {
  return approved ? "preview" : "definitions";
}

export function DatasetPanel({
  snapshot,
  snapshots,
  tab: chosenTab,
  onTabChange,
  onOpenVersion,
  reveal,
  onRevealed,
  onDeleted,
  onReimport,
}: {
  snapshot: SnapshotSummary;
  snapshots: SnapshotSummary[];
  /** null: the dataset's default tab (see defaultDatasetTab). */
  tab: DatasetTab | null;
  onTabChange: (tab: DatasetTab) => void;
  onOpenVersion: (snapshotId: string) => void;
  /** Bring the dataset into view, and with "focus" move focus to its heading too. */
  reveal: "focus" | "scroll" | null;
  onRevealed: () => void;
  onDeleted: () => void;
  onReimport?: () => void;
}) {
  const base = useId();
  const ws = useWorkspace();
  const queryClient = useQueryClient();
  const [deleting, setDeleting] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState<"idle" | "confirm" | "force">("idle");
  const [forceReason, setForceReason] = useState<string | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  async function removeDataset(force = false) {
    setDeleting(true);
    setDeleteError(null);
    try {
      await deleteSnapshot(ws.id, snapshot.snapshot_id, force);
      setConfirmDelete("idle");
      setForceReason(null);
      await queryClient.invalidateQueries({ queryKey: ["snapshots", ws.id] });
      onDeleted();
    } catch (err) {
      if (!force && err instanceof ApiError && err.status === 409) {
        setConfirmDelete("force");
        setForceReason(err.message);
      } else {
        setDeleteError(errorMessage(err, "Couldn't delete this dataset."));
      }
    } finally {
      setDeleting(false);
    }
  }
  const semantics = useSemantics(snapshot.snapshot_id);
  const approved = semantics.data?.approved ?? Boolean(snapshot.approved);
  const tab = chosenTab ?? defaultDatasetTab(Boolean(snapshot.approved));
  const [table, setTable] = useState(snapshot.tables[0] ?? "");
  const headingRef = useRef<HTMLHeadingElement>(null);
  const tabRefs = useRef<(HTMLButtonElement | null)[]>([]);
  const cancelDeleteRef = useRef<HTMLButtonElement>(null);
  const actionsWrapRef = useRef<HTMLDivElement>(null);
  const versions = snapshots.filter((s) => s.source_id === snapshot.source_id);
  const tableDetails = new Map((snapshot.table_details ?? []).map((t) => [t.name, t]));

  useEffect(() => {
    if (confirmDelete !== "idle") cancelDeleteRef.current?.focus();
  }, [confirmDelete]);

  useEffect(() => {
    if (!reveal) return;
    headingRef.current?.scrollIntoView({ block: "nearest" });
    if (reveal === "focus") headingRef.current?.focus({ preventScroll: true });
    onRevealed();
  }, [reveal, onRevealed]);

  function handleTabKey(e: React.KeyboardEvent, index: number) {
    const last = TABS.length - 1;
    const next =
      e.key === "ArrowRight" ? (index === last ? 0 : index + 1)
      : e.key === "ArrowLeft" ? (index === 0 ? last : index - 1)
      : e.key === "Home" ? 0
      : e.key === "End" ? last
      : null;
    if (next === null) return;
    e.preventDefault();
    onTabChange(TABS[next].id);
    tabRefs.current[next]?.focus();
  }

  const meta = [
    familyLabel(snapshot.source_family),
    snapshot.version > 1 ? `version ${snapshot.version}` : null,
    `${snapshot.total_rows.toLocaleString()} rows`,
    snapshot.total_normalized_bytes != null ? formatBytes(snapshot.total_normalized_bytes) : null,
    `imported ${relativeTime(snapshot.created_at)}`,
    snapshot.data_through ? dataThrough(snapshot.data_through) : null,
  ].filter(Boolean);

  function renderTab() {
    switch (tab) {
      case "definitions":
        return <DefinitionsTab snapshotId={snapshot.snapshot_id} tables={snapshot.table_details ?? []} />;
      case "profile":
        return <ProfileTab snapshot={snapshot} table={table} />;
      case "preview":
        return <PreviewTab snapshot={snapshot} table={table} />;
      case "notes":
        return <NotesTab snapshot={snapshot} />;
      case "details":
        return (
          <div className="space-y-6">
            <section aria-labelledby={`${base}-versions`} className="space-y-2">
              <h4 id={`${base}-versions`} className="text-sm font-semibold text-ink">
                Versions
              </h4>
              <VersionsTab snapshot={snapshot} versions={versions} onOpen={onOpenVersion} />
            </section>
            <section aria-labelledby={`${base}-import`} className="space-y-2">
              <h4 id={`${base}-import`} className="text-sm font-semibold text-ink">
                About the import
              </h4>
              <DiagnosticsTab snapshot={snapshot} />
            </section>
          </div>
        );
    }
  }

  return (
    <div className={cx(cardCls, "min-w-0 space-y-4 p-5 sm:p-6")}>
      {/* From 640px a long name wraps beside the actions instead of pushing them onto a line of their own. */}
      <div className="flex items-start justify-between gap-3 max-sm:flex-wrap">
        <div className="flex min-w-0 grow basis-60 items-start gap-3">
          <ConnectorLogo id={logoIdForFamily(snapshot.source_family) ?? "uploaded_file"} size="md" />
          <div className="min-w-0">
            <h3 ref={headingRef} tabIndex={-1} data-route-focus="" className="break-words text-lg font-semibold leading-snug text-ink">
              {datasetLabel(snapshot)}
            </h3>
            <p className="mt-0.5 text-xs text-secondary">{meta.join(" · ")}</p>
          </div>
        </div>
        <div ref={actionsWrapRef} className="flex shrink-0 flex-wrap items-center justify-end gap-2">
          {/* The point of an approved dataset is asking about it, so this is the panel's one solid button. Other states
              are named once, in the list and in the notice below, not again here. */}
          {approved && !snapshot.unavailable_tables?.length && (
            <Link href={`/ask?dataset=${encodeURIComponent(snapshot.snapshot_id)}`} className={btn.primary}>
              Ask about this data
            </Link>
          )}
          {/* A dataset waiting for approval shows its next step here, so the delete icon never stands alone; on the
              definitions tab the list's own Approve button is that step. */}
          {!approved && !snapshot.unavailable_tables?.length && tab !== "definitions" && (
            <button
              type="button"
              className={btn.primary}
              onClick={() => {
                onTabChange("definitions");
                requestAnimationFrame(() => {
                  const approve = document.querySelector<HTMLButtonElement>("[data-approve-definitions]");
                  approve?.scrollIntoView({ block: "nearest" });
                  approve?.focus({ preventScroll: true });
                });
              }}
            >
              Review and approve
            </button>
          )}
          {onReimport && (
            <button type="button" onClick={onReimport} className={btn.secondary}>
              Import new version
            </button>
          )}
          {/* Deleting is the only other action, so it gets its own labelled icon instead of a one-item menu. */}
          <button
            type="button"
            data-delete-dataset=""
            aria-label={`Delete ${datasetLabel(snapshot)}`}
            title="Delete dataset"
            disabled={deleting || confirmDelete !== "idle"}
            onClick={() => setConfirmDelete("confirm")}
            className={btn.iconDanger}
          >
            <Icon name="trash" className="h-4 w-4" />
          </button>
        </div>
      </div>

      {snapshot.unavailable_tables?.length ? (
        <Notice tone="err" title="Stored files are missing">
          The data for {snapshot.unavailable_tables.join(", ")} can&apos;t be read any more. Import a new version to keep asking about this dataset.
        </Notice>
      ) : null}

      {confirmDelete !== "idle" && (
        <Notice
          tone="err"
          title={confirmDelete === "force" ? "This dataset is referenced by existing runs or pins" : `Delete ${datasetLabel(snapshot)}?`}
          action={
            <>
              <button
                type="button"
                className={dangerConfirmBtnCls}
                disabled={deleting}
                onClick={() => void removeDataset(confirmDelete === "force")}
              >
                {deleting && <Spinner />}
                {deleting ? "Deleting…" : confirmDelete === "force" ? "Delete anyway" : "Confirm delete"}
              </button>
              <button
                ref={cancelDeleteRef}
                type="button"
                className={btn.secondary}
                disabled={deleting}
                onClick={() => {
                  setConfirmDelete("idle");
                  setForceReason(null);
                  requestAnimationFrame(() => actionsWrapRef.current?.querySelector<HTMLButtonElement>("[data-delete-dataset]")?.focus());
                }}
              >
                Cancel
              </button>
            </>
          }
        >
          {confirmDelete === "force"
            ? `${forceReason ?? "Existing answers or pins use this version."} Deleting removes the imported data; past answers stay readable.`
            : "Its imported data is removed; past answers stay readable."}
        </Notice>
      )}

      {deleteError && (
        <Notice tone="err" title="Couldn't delete this dataset">
          {deleteError}
        </Notice>
      )}

      {/* On the definitions tab the list and its Approve button say this already. */}
      {!approved && tab !== "definitions" && (
        <Notice tone="info" title="Check what Ask can count, then approve it">
          Ask answers only from data you&apos;ve approved.
        </Notice>
      )}

      <HScroll label="Dataset sections">
        <div role="tablist" aria-label="Dataset sections" className="flex w-max min-w-full border-b border-border">
          {TABS.map((t, i) => {
            const active = t.id === tab;
            return (
              <button
                key={t.id}
                ref={(el) => {
                  tabRefs.current[i] = el;
                }}
                type="button"
                role="tab"
                id={`${base}-tab-${t.id}`}
                aria-selected={active}
                aria-controls={`${base}-panel-${t.id}`}
                tabIndex={active ? 0 : -1}
                onClick={() => onTabChange(t.id)}
                onKeyDown={(e) => handleTabKey(e, i)}
                className={cx(
                  "-mb-px inline-flex min-h-[40px] items-center gap-1.5 border-b-2 px-3.5 text-sm transition-colors",
                  coarseTallCls,
                  active ? "border-accent font-medium text-ink" : "border-transparent text-secondary hover:text-ink"
                )}
              >
                {t.label}
                {t.id === "details" && versions.length > 1 && <span className="tabular-nums text-xs text-secondary">{versions.length} versions</span>}
              </button>
            );
          })}
        </div>
      </HScroll>

      {TABS.map((t) => (
        <div
          key={t.id}
          role="tabpanel"
          id={`${base}-panel-${t.id}`}
          aria-labelledby={`${base}-tab-${t.id}`}
          hidden={t.id !== tab}
          className="space-y-4"
        >
          {t.id === tab && (
            <>
              {(tab === "profile" || tab === "preview") && snapshot.tables.length > 1 && (
                <div className="max-w-sm">
                  <RichSelect
                    label="Table"
                    value={table}
                    onChange={setTable}
                    options={snapshot.tables.map((name) => {
                      const rows = tableDetails.get(name)?.row_count;
                      return { value: name, label: name, sublabel: rows != null ? `${rows.toLocaleString()} rows` : undefined };
                    })}
                  />
                </div>
              )}
              <ErrorBoundary key={`${snapshot.snapshot_id}-${tab}-${table}`} title="This tab couldn't be shown">
                {renderTab()}
              </ErrorBoundary>
            </>
          )}
        </div>
      ))}
    </div>
  );
}
