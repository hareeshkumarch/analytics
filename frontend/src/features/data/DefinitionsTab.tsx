"use client";

import React, { useMemo, useState } from "react";
import Link from "next/link";
import { Badge, EmptyState, Notice, SearchInput, Segmented, Skeleton, Spinner, btn, btnSm, cx, inputSmCls, textBtnLgCls } from "@/components/ui";
import { errorHint, errorMessage } from "@/lib/api/client";
import { isVersionConflict, useApproveSemantics, useSemantics, useUpdateSemantics, type NewMetric, type Polarity } from "@/lib/api/semantics";
import { AddMetricForm, previewExpression, type TableDetail } from "@/features/data/AddMetricForm";
import { DataTable, cellCls, rowCls } from "@/features/data/DataTable";
import { describeMetric, needsFormula } from "@/features/data/describeMetric";
import { RISE_OPTIONS, riseLabel } from "@/features/data/polarity";
import { toast } from "@/lib/toast";

interface DraftMetric {
  display_name: string;
  unit: string;
  currency: string;
  /** Only when the user chose one: a metric keeps being read from its name until then. */
  polarity?: Polarity;
}

export function DefinitionsTab({ snapshotId, tables = [] }: { snapshotId: string; tables?: TableDetail[] }) {
  const semantics = useSemantics(snapshotId);
  const approve = useApproveSemantics(snapshotId);
  const updateSemantics = useUpdateSemantics(snapshotId);
  const data = semantics.data;

  const [query, setQuery] = useState("");
  const [editing, setEditing] = useState(false);
  const [drafts, setDrafts] = useState<Record<string, DraftMetric>>({});
  const [removedIds, setRemovedIds] = useState<Set<string>>(() => new Set());
  // Metrics the user defined in this edit session; saved with the draft (the server checks them then).
  const [pendingAdds, setPendingAdds] = useState<NewMetric[]>([]);
  // The formulas are for people who want to check the maths; everyone else reads the sentence.
  const [showFormulas, setShowFormulas] = useState(false);

  const metrics = data?.metrics;
  const visibleMetrics = useMemo(() => {
    const list = metrics ?? [];
    const q = query.trim().toLowerCase();
    if (!q) return list;
    return list.filter(
      (m) =>
        m.display_name.toLowerCase().includes(q) ||
        m.expression.toLowerCase().includes(q) ||
        m.grain.toLowerCase().includes(q) ||
        (m.currency ?? m.unit ?? "").toLowerCase().includes(q),
    );
  }, [metrics, query]);

  if (semantics.isLoading) return <Skeleton className="h-40" />;
  if (semantics.error || !data) {
    return (
      <Notice
        tone="err"
        title="Couldn't load the definitions"
        action={
          <button type="button" className={btn.secondary} onClick={() => void semantics.refetch()}>
            Try again
          </button>
        }
      >
        {errorMessage(semantics.error, "No definitions were found for this dataset.")}
      </Notice>
    );
  }

  function startEditing() {
    if (!data) return;
    const init: Record<string, DraftMetric> = {};
    for (const m of data.metrics) {
      init[m.metric_id] = {
        display_name: m.display_name,
        unit: m.unit ?? "",
        currency: m.currency ?? "",
      };
    }
    setDrafts(init);
    setRemovedIds(new Set());
    setPendingAdds([]);
    updateSemantics.reset();
    setEditing(true);
  }

  async function saveEdits(e: React.FormEvent) {
    e.preventDefault();
    // Only an explicit "Save changes" in edit mode saves. Without this, Enter in any field of the tab (the metric
    // filter included) submitted the form and wrote a new, unapproved draft version.
    if (!editing || !data || updateSemantics.isPending) return;
    const editedMetrics = data.metrics
      .filter((m) => !removedIds.has(m.metric_id))
      .map((m) => {
        const d = drafts[m.metric_id];
        return {
          metric_id: m.metric_id,
          display_name: (d?.display_name ?? m.display_name).trim() || m.display_name,
          unit: d ? (d.unit.trim() || null) : (m.unit ?? null),
          currency: d ? (d.currency.trim() || null) : (m.currency ?? null),
          polarity: d?.polarity,
        };
      });
    try {
      await updateSemantics.mutateAsync({
        expected_version: data.version,
        metrics: editedMetrics,
        remove_metric_ids: Array.from(removedIds),
        add_metrics: pendingAdds,
      });
      setEditing(false);
      setPendingAdds([]);
      toast(pendingAdds.length ? `Definitions updated: ${pendingAdds.length} metric${pendingAdds.length === 1 ? "" : "s"} added.` : "Definitions updated.");
    } catch {
      // Handled via updateSemantics.error Notice below.
    }
  }

  const count = data.metrics.length;
  const activeError = updateSemantics.error ?? approve.error;

  return (
    <form onSubmit={(e) => void saveEdits(e)} className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-body">
          {data.approved
            ? `Ask can count ${count === 1 ? "this 1 thing" : `these ${count} things`} in this data.`
            : `Ask suggests ${count === 1 ? "this 1 thing" : `these ${count} things`} it can count. Check the list, then approve it.`}
        </p>
        <div className="flex flex-wrap items-center gap-2">
          {editing ? (
            <>
              <button
                type="button"
                className={btn.secondary}
                onClick={() => {
                  setEditing(false);
                  setPendingAdds([]);
                  // Drop the unsaved renames and removals too, so nothing stale can be saved later.
                  setDrafts({});
                  setRemovedIds(new Set());
                }}
                disabled={updateSemantics.isPending}
              >
                Cancel
              </button>
              <button type="submit" className={btn.primary} disabled={updateSemantics.isPending}>
                {updateSemantics.isPending && <Spinner />}
                {updateSemantics.isPending ? "Saving…" : "Save changes"}
              </button>
            </>
          ) : (
            <>
              {(count > 0 || tables.length > 0) && (
                <button type="button" className={btn.secondary} onClick={startEditing} disabled={approve.isPending || semantics.isFetching}>
                  Edit definitions
                </button>
              )}
              {data.approved ? (
                <Badge tone="ok" dot>
                  Approved
                </Badge>
              ) : (
                <button
                  type="button"
                  data-approve-definitions=""
                  className={btn.primary}
                  disabled={approve.isPending || semantics.isFetching}
                  onClick={() => {
                    if (!approve.isPending) approve.mutate(data.version);
                  }}
                >
                  {approve.isPending && <Spinner />}
                  {approve.isPending ? "Approving…" : "Approve definitions"}
                </button>
              )}
            </>
          )}
        </div>
      </div>

      {editing && data.approved && (
        <Notice tone="warn" title="Editing creates a new draft">
          Saving changes creates an unapproved draft version that needs approval before Ask uses it.
        </Notice>
      )}

      <div aria-live="polite" className="space-y-2">
        {approve.isSuccess && data.approved && !editing && (
          <Notice
            tone="ok"
            title="Definitions approved"
            action={
              <Link href={`/ask?dataset=${encodeURIComponent(snapshotId)}`} className={btn.secondary}>
                Ask about this data
              </Link>
            }
          >
            Ask can now answer questions from this dataset.
          </Notice>
        )}
        {activeError &&
          (isVersionConflict(activeError) ? (
            <Notice tone="warn" title="These definitions changed since you opened them">
              The latest version is shown below. Review it, then try again.
            </Notice>
          ) : (
            <Notice tone="err" title={errorMessage(activeError, "Couldn't update the definitions.")}>
              {errorHint(activeError)}
            </Notice>
          ))}
      </div>

      {count > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
          <div className="w-full max-w-xs">
            <SearchInput dense label="Filter metrics" placeholder="Filter the list" value={query} onChange={setQuery} />
          </div>
          <button type="button" aria-pressed={showFormulas} className={textBtnLgCls} onClick={() => setShowFormulas((v) => !v)}>
            {showFormulas ? "Hide formulas" : "Show formulas"}
          </button>
        </div>
      )}

      {count === 0 && pendingAdds.length === 0 ? (
        <EmptyState
          title="Nothing suggested yet"
          body={
            editing
              ? "Add the metrics your business uses below."
              : "You can still approve: Ask then answers from the tables directly. Use Edit definitions to add your own."
          }
        />
      ) : visibleMetrics.length === 0 && pendingAdds.length === 0 ? (
        <EmptyState title="No matching metrics" body="Clear the filter to see every proposed metric." />
      ) : (
        <DataTable
          label="What Ask can count"
          minWidth="sm:min-w-[560px]"
          stack
          head={[
            "Name",
            "What it counts",
            ...(showFormulas ? ["Formula"] : []),
            ...(editing ? ["Unit / Currency", { label: "Actions", srOnly: true }] : ["Measured in", "If it goes up"]),
          ]}
        >
          {visibleMetrics.map((m) => {
            const removed = removedIds.has(m.metric_id);
            const draft = drafts[m.metric_id] ?? {
              display_name: m.display_name,
              unit: m.unit ?? "",
              currency: m.currency ?? "",
            };
            return (
              <tr key={m.metric_id} className={rowCls}>
                <td data-stack-lead="" className={cx(cellCls, "font-medium", removed ? "text-secondary" : "text-ink")}>
                  {editing && !removed ? (
                    <input
                      aria-label={`Metric name for ${m.display_name}`}
                      value={draft.display_name}
                      maxLength={120}
                      onChange={(ev) =>
                        setDrafts((prev) => ({
                          ...prev,
                          [m.metric_id]: { ...draft, display_name: ev.target.value },
                        }))
                      }
                      className={cx(inputSmCls, "min-w-[140px]")}
                    />
                  ) : (
                    <span className={removed ? "line-through" : undefined}>{m.display_name}</span>
                  )}
                </td>
                <td data-label="What it counts" data-stack-wide="" className={cx(cellCls, removed ? "text-secondary" : "text-body")}>
                  {describeMetric(m.expression, m.grain)}
                  {/* When the sentence can't say which rows are counted, the formula is shown right here. */}
                  {!showFormulas && needsFormula(m.expression) && <span className="mt-0.5 block font-mono text-xs text-secondary">{m.expression}</span>}
                </td>
                {showFormulas && <td data-label="Formula" data-stack-wide="" className={cx(cellCls, "font-mono text-xs", removed ? "text-secondary" : "text-body")}>{m.expression}</td>}
                <td data-label={editing ? "Unit / Currency" : "Measured in"} data-stack-wide={editing ? "" : undefined} className={cx(cellCls, "text-secondary")}>
                  {editing && !removed ? (
                    <div className="space-y-2">
                      <div className="flex items-center gap-1.5">
                        <input
                          aria-label={`Unit for ${m.display_name}`}
                          placeholder="Unit"
                          value={draft.unit}
                          maxLength={32}
                          onChange={(ev) =>
                            setDrafts((prev) => ({
                              ...prev,
                              [m.metric_id]: { ...draft, unit: ev.target.value },
                            }))
                          }
                          className={cx(inputSmCls, "min-w-0 flex-1 font-mono sm:w-28 sm:flex-none")}
                        />
                        <input
                          aria-label={`Currency for ${m.display_name}`}
                          placeholder="Currency"
                          value={draft.currency}
                          maxLength={16}
                          onChange={(ev) =>
                            setDrafts((prev) => ({
                              ...prev,
                              [m.metric_id]: { ...draft, currency: ev.target.value },
                            }))
                          }
                          className={cx(inputSmCls, "min-w-0 flex-1 font-mono uppercase sm:w-24 sm:flex-none")}
                        />
                      </div>
                      <div>
                        <span className="mb-1 block text-xs">If it goes up</span>
                        <Segmented
                          label={`If ${m.display_name} goes up`}
                          options={RISE_OPTIONS}
                          value={draft.polarity ?? m.polarity}
                          onChange={(polarity) => setDrafts((prev) => ({ ...prev, [m.metric_id]: { ...draft, polarity } }))}
                        />
                      </div>
                    </div>
                  ) : (
                    m.currency ?? m.unit
                  )}
                </td>
                {editing ? (
                  <td data-stack-wide="" className={cx(cellCls, "text-right")}>
                    <button
                      type="button"
                      className={cx(btnSm.ghost, "max-sm:-ml-2.5")}
                      onClick={() =>
                        setRemovedIds((prev) => {
                          const next = new Set(prev);
                          if (next.has(m.metric_id)) next.delete(m.metric_id);
                          else next.add(m.metric_id);
                          return next;
                        })
                      }
                    >
                      {removed ? "Restore" : "Remove"}
                    </button>
                  </td>
                ) : (
                  <td data-label="If it goes up" className={cx(cellCls, "text-secondary")}>
                    {riseLabel(m.polarity)}
                  </td>
                )}
              </tr>
            );
          })}
          {pendingAdds.map((m, i) => (
            <tr key={`new-${i}`} className={rowCls}>
              <td data-stack-lead="" className={cx(cellCls, "font-medium text-ink")}>
                <span className="inline-flex items-center gap-2">
                  {m.display_name}
                  <Badge tone="neutral">New</Badge>
                </span>
              </td>
              <td data-label="What it counts" data-stack-wide="" className={cx(cellCls, "text-body")}>{describeMetric(previewExpression(m), m.table)}</td>
              {showFormulas && <td data-label="Formula" data-stack-wide="" className={cx(cellCls, "font-mono text-xs text-body")}>{previewExpression(m)}</td>}
              <td data-label="Unit / Currency" className={cx(cellCls, "text-secondary")}>
                {m.currency?.toUpperCase() ?? (m.func.startsWith("count") ? "count" : "")}
                {m.polarity && <span className="mt-0.5 block text-xs">If it goes up: {riseLabel(m.polarity).toLowerCase()}</span>}
              </td>
              <td data-stack-wide="" className={cx(cellCls, "text-right")}>
                <button
                  type="button"
                  className={cx(btnSm.ghost, "max-sm:-ml-2.5")}
                  aria-label={`Discard new metric ${m.display_name}`}
                  onClick={() => setPendingAdds((prev) => prev.filter((_, j) => j !== i))}
                >
                  Discard
                </button>
              </td>
            </tr>
          ))}
        </DataTable>
      )}

      {editing && tables.length > 0 && <AddMetricForm tables={tables} onAdd={(m) => setPendingAdds((prev) => [...prev, m])} />}
    </form>
  );
}
