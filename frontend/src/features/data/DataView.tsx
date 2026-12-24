"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { PageHeader } from "@/components/PageHeader";
import { toast } from "@/lib/toast";
import { Icon } from "@/components/Icon";
import { SectionRule } from "@/components/Rule";
import { Notice, btn, cardCls, cx } from "@/components/ui";
import { setUrlParam } from "@/lib/url";
import { CONNECTOR_BY_ID, ConnectorId } from "@/lib/connectors";
import { isSampleDataset } from "@/lib/sample";
import { SnapshotSummary, datasetLabel, useCanEdit, useServerDown, useSnapshots } from "@/lib/workspace";
import { ConnectSource, ReimportTarget } from "@/features/data/ConnectSource";
import { DatasetList } from "@/features/data/DatasetList";
import { DatasetPanel, DatasetTab, datasetTabFromParam } from "@/features/data/DatasetPanel";

export function DataView() {
  const snapshotsQuery = useSnapshots();
  const serverDown = useServerDown();
  const snapshots = useMemo(() => snapshotsQuery.data?.snapshots ?? [], [snapshotsQuery.data]);
  const [chosenId, setChosenId] = useState<string | null>(null);
  const [tab, setTab] = useState<DatasetTab | null>(null);
  const [reveal, setReveal] = useState<{ id: string; focus: boolean } | null>(null);
  const clearReveal = useCallback(() => setReveal(null), []);
  const [reimport, setReimport] = useState<ReimportTarget | null>(null);
  const [adding, setAdding] = useState(false);

  useEffect(() => {
    const follow = (first: boolean) => {
      const params = new URLSearchParams(window.location.search);
      const dataset = params.get("dataset");
      const linkedTab = datasetTabFromParam(params.get("tab"));
      if (dataset) {
        setChosenId(dataset);
        if (first) setReveal({ id: dataset, focus: false });
      } else if (!first) setChosenId(null);
      if (linkedTab || !first) setTab(linkedTab);
    };
    follow(true);
    const onBack = () => follow(false);
    window.addEventListener("popstate", onBack);
    return () => window.removeEventListener("popstate", onBack);
  }, []);

  const selected = snapshots.find((s) => s.snapshot_id === chosenId) ?? snapshots[0] ?? null;
  const missing = Boolean(chosenId && snapshotsQuery.data && !snapshots.some((s) => s.snapshot_id === chosenId));
  const approvedCount = snapshots.filter((s) => s.approved).length;
  const hasData = snapshots.length > 0;
  const canEdit = useCanEdit();
  const showSources = canEdit && ((!snapshotsQuery.isLoading && !hasData) || adding || Boolean(reimport));

  function closeSources() {
    setAdding(false);
    setReimport(null);
  }

  function select(id: string, nextTab?: DatasetTab, reveal = false) {
    setChosenId(id);
    setUrlParam("dataset", id, "push");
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
        live: Boolean(snapshot.live),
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
          hasData && !serverDown && canEdit ? (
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
            toast("Added. Check what Ask can count, then approve it.");
          }}
          offerSample={!snapshots.some(isSampleDataset)}
        />
      )}

      {!serverDown && (hasData || snapshotsQuery.isLoading || snapshotsQuery.error) && (
        <section aria-labelledby="datasets-title" className="min-w-0 space-y-4">
          <SectionRule id="datasets-title" label="Datasets" meta={hasData ? `${approvedCount} of ${snapshots.length} approved` : undefined} />
          {missing && (
            <Notice tone="warn" title="That dataset wasn't found">
              It may have been deleted. Showing the newest dataset instead.
            </Notice>
          )}
          <div className={cx(cardCls, "grid grid-cols-1 overflow-hidden lg:grid-cols-[minmax(240px,280px)_minmax(0,1fr)]")}>
            <div className={cx("min-w-0 bg-sidebar/60 p-3 dark:bg-canvas/40", selected && "border-b border-border lg:border-b-0 lg:border-r")}>
            <DatasetList
              snapshots={snapshots}
              loading={snapshotsQuery.isLoading}
              error={snapshotsQuery.error}
              onRetry={() => void snapshotsQuery.refetch()}
              selectedId={selected?.snapshot_id ?? null}
              onSelect={(id) => {
                setTab(null);
                setUrlParam("tab", null);
                select(id);
              }}
            />
            </div>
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
                onStay={() => setChosenId(selected.snapshot_id)}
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
