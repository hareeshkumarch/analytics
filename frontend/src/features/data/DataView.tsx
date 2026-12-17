"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { PageHeader } from "@/components/PageHeader";
import { toast } from "@/lib/toast";
import { Icon } from "@/components/Icon";
import { Notice, btn, cx, sectionTitleCls } from "@/components/ui";
import { setUrlParam } from "@/lib/url";
import { CONNECTOR_BY_ID, ConnectorId } from "@/lib/connectors";
import { isSampleDataset } from "@/lib/sample";
import { SnapshotSummary, datasetLabel, useServerDown, useSnapshots } from "@/lib/workspace";
import { ConnectSource, ReimportTarget } from "@/features/data/ConnectSource";
import { DatasetList } from "@/features/data/DatasetList";
import { DatasetPanel, DatasetTab, datasetTabFromParam } from "@/features/data/DatasetPanel";

export function DataView() {
  const snapshotsQuery = useSnapshots();
  const serverDown = useServerDown();
  const snapshots = useMemo(() => snapshotsQuery.data?.snapshots ?? [], [snapshotsQuery.data]);
  const [chosenId, setChosenId] = useState<string | null>(null);
  // null: each dataset opens on its own default tab (its data once approved, else the list to approve).
  const [tab, setTab] = useState<DatasetTab | null>(null);
  // A dataset opened from this page is scrolled to and focused; one opened from a link is only scrolled to, so the first
  // Tab still reaches the skip link and the sidebar.
  const [reveal, setReveal] = useState<{ id: string; focus: boolean } | null>(null);
  const clearReveal = useCallback(() => setReveal(null), []);
  const [reimport, setReimport] = useState<ReimportTarget | null>(null);
  const [adding, setAdding] = useState(false);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const dataset = params.get("dataset");
    const linkedTab = datasetTabFromParam(params.get("tab"));
    if (dataset) {
      setChosenId(dataset);
      setReveal({ id: dataset, focus: false });
    }
    if (linkedTab) setTab(linkedTab);
  }, []);

  const selected = snapshots.find((s) => s.snapshot_id === chosenId) ?? snapshots[0] ?? null;
  const missing = Boolean(chosenId && snapshotsQuery.data && !snapshots.some((s) => s.snapshot_id === chosenId));
  const approvedCount = snapshots.filter((s) => s.approved).length;
  const hasData = snapshots.length > 0;
  const showSources = (!snapshotsQuery.isLoading && !hasData) || adding || Boolean(reimport);

  function closeSources() {
    setAdding(false);
    setReimport(null);
  }

  function select(id: string, nextTab?: DatasetTab, reveal = false) {
    setChosenId(id);
    setUrlParam("dataset", id);
    if (nextTab) changeTab(nextTab);
    if (reveal) setReveal({ id, focus: true });
  }

  function reimportOf(snapshot: SnapshotSummary): (() => void) | undefined {
    const saved = snapshot.reimport;
    const connectorId = saved?.connector_id as ConnectorId | null | undefined;
    if (!saved || !connectorId || !CONNECTOR_BY_ID.has(connectorId)) return undefined;
    return () =>
      setReimport((prev) => ({
        connectorId,
        sourceId: snapshot.source_id,
        label: datasetLabel(snapshot),
        values: Object.fromEntries(Object.entries(saved.values).map(([k, v]) => [k, typeof v === "number" ? String(v) : v])),
        selectedTables: saved.selected_tables,
        nonce: (prev?.nonce ?? 0) + 1,
      }));
  }

  function changeTab(next: DatasetTab) {
    setTab(next);
    setUrlParam("tab", next);
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Data"
        description="Bring in your data, check what Ask can count in it, and approve it. Then ask questions about it."
        action={
          hasData && !serverDown ? (
            // The name stays "Add data" whether the sources are open or not, so the button never jumps; the chevron and
            // aria-expanded say which.
            <button
              type="button"
              aria-expanded={showSources}
              aria-controls="add-data"
              className={btn.secondary}
              onClick={() => (showSources ? closeSources() : setAdding(true))}
            >
              Add data
              <Icon name="chevron-down" className={cx("h-3.5 w-3.5 transition-transform", showSources && "rotate-180")} />
            </button>
          ) : undefined
        }
      />

      {!serverDown && showSources && (
        <ConnectSource
          reimport={reimport}
          onCancelReimport={closeSources}
          onImported={(id) => {
            closeSources();
            select(id, "definitions", true);
            toast("Imported. Check what Ask can count, then approve it.");
          }}
          offerSample={!snapshots.some(isSampleDataset)}
        />
      )}

      {!serverDown && (hasData || snapshotsQuery.isLoading || snapshotsQuery.error) && (
        <section aria-labelledby="datasets-title" className="min-w-0 space-y-4">
          <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
            <h2 id="datasets-title" className={sectionTitleCls}>
              Datasets
            </h2>
            {hasData && (
              <span className="text-xs text-secondary">
                {approvedCount} of {snapshots.length} approved
              </span>
            )}
          </div>
          {missing && (
            <Notice tone="warn" title="That dataset wasn't found">
              It may have been deleted. Showing the newest dataset instead.
            </Notice>
          )}
          <div className="grid grid-cols-1 gap-5 lg:grid-cols-[minmax(240px,280px)_minmax(0,1fr)] lg:items-start lg:gap-6">
            <DatasetList
              snapshots={snapshots}
              loading={snapshotsQuery.isLoading}
              error={snapshotsQuery.error}
              onRetry={() => void snapshotsQuery.refetch()}
              selectedId={selected?.snapshot_id ?? null}
              onSelect={(id) => {
                // Another dataset opens on its own default tab.
                setTab(null);
                setUrlParam("tab", null);
                select(id);
              }}
            />
            {selected && (
              <DatasetPanel
                key={selected.snapshot_id}
                snapshot={selected}
                snapshots={snapshots}
                tab={tab}
                onTabChange={changeTab}
                onOpenVersion={(id) => select(id, undefined, true)}
                reveal={reveal?.id === selected.snapshot_id ? (reveal.focus ? "focus" : "scroll") : null}
                onRevealed={clearReveal}
                onReimport={reimportOf(selected)}
                onDeleted={() => {
                  setChosenId(null);
                  setUrlParam("dataset", null);
                }}
              />
            )}
          </div>
        </section>
      )}
    </div>
  );
}
