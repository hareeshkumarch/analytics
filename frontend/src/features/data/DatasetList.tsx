"use client";

import React, { useState } from "react";
import { ConnectorLogo, logoIdForFamily } from "@/components/ConnectorLogo";
import { EmptyState, FilterChips, Notice, SearchInput, Skeleton, btn, cx, navActiveCls, navIdleCls } from "@/components/ui";
import { errorMessage } from "@/lib/api/client";
import { familyLabel } from "@/lib/connectors";
import { SnapshotSummary, datasetLabel, datasetTables, relativeTime } from "@/lib/workspace";

type StatusFilter = "all" | "draft" | "approved";

export function DatasetList({
  snapshots,
  loading,
  error,
  onRetry,
  selectedId,
  onSelect,
}: {
  snapshots: SnapshotSummary[];
  loading: boolean;
  error: unknown;
  onRetry: () => void;
  selectedId: string | null;
  onSelect: (id: string) => void;
}) {
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState<StatusFilter>("all");

  if (loading) {
    return (
      <div className="space-y-2" aria-hidden="true">
        {[0, 1, 2].map((i) => (
          <Skeleton key={i} className="h-14" />
        ))}
      </div>
    );
  }
  if (error) {
    return (
      <Notice
        tone="err"
        title="Couldn't load datasets"
        action={
          <button type="button" className={btn.secondary} onClick={onRetry}>
            Try again
          </button>
        }
      >
        {errorMessage(error)}
      </Notice>
    );
  }
  if (!snapshots.length) {
    return <EmptyState title="No datasets yet" body="Pick a source under Add data. Each import becomes a read-only snapshot you can review here." />;
  }

  const q = query.trim().toLowerCase();
  const matches = q
    ? // Includes the name shown on the row (display_name), so typing what you see always finds it.
      snapshots.filter((s) => `${datasetLabel(s)} ${s.tables.join(" ")} ${s.source_id} ${familyLabel(s.source_family)}`.toLowerCase().includes(q))
    : snapshots;
  const approvedCount = matches.filter((s) => s.approved).length;
  const visible = status === "all" ? matches : matches.filter((s) => Boolean(s.approved) === (status === "approved"));

  return (
    <div className="space-y-3">
      {snapshots.length > 5 && (
        <div className="flex flex-col gap-2">
          <SearchInput label="Search datasets" placeholder="Search datasets" value={query} onChange={setQuery} />
          {/* Short labels and equal chips, so the three fit the list column on one line. */}
          <FilterChips
            fill
            label="Dataset status"
            value={status}
            onChange={setStatus}
            options={[
              { value: "all", label: "All", count: matches.length },
              { value: "draft", label: "To approve", count: matches.length - approvedCount },
              { value: "approved", label: "Approved", count: approvedCount },
            ]}
          />
        </div>
      )}
      {visible.length === 0 ? (
        <p className="text-sm text-secondary">No datasets match.</p>
      ) : (
        // Beside the dataset (from 1024px) the list scrolls on its own; stacked above it, the page does the scrolling.
        <ul role="list" aria-label="Datasets" className="space-y-0.5 lg:max-h-[calc(100vh-15rem)] lg:overflow-y-auto">
          {visible.map((s) => {
            const active = s.snapshot_id === selectedId;
            return (
              <li key={s.snapshot_id}>
                <button
                  type="button"
                  aria-current={active ? "true" : undefined}
                  title={datasetLabel(s)}
                  onClick={() => onSelect(s.snapshot_id)}
                  className={cx("flex w-full items-start gap-3 rounded-md px-2.5 py-2 text-left transition-colors", active ? navActiveCls : navIdleCls)}
                >
                  <ConnectorLogo id={logoIdForFamily(s.source_family) ?? "uploaded_file"} />
                  <span className="min-w-0 flex-1">
                    <span className={cx("line-clamp-2 break-words text-base text-ink", active ? "font-semibold" : "font-medium")}>{datasetLabel(s)}</span>
                    {/* Only a state that needs attention is named; approved is the normal state. */}
                    {(s.unavailable_tables?.length || !s.approved) && (
                      <span className={cx("mt-0.5 flex items-center gap-1.5 text-xs font-medium", s.unavailable_tables?.length ? "text-err" : "text-warn")}>
                        <span aria-hidden="true" className={cx("h-1.5 w-1.5 rounded-full", s.unavailable_tables?.length ? "bg-err-dot" : "bg-warn-dot")} />
                        {s.unavailable_tables?.length ? "Files missing" : "Needs approval"}
                      </span>
                    )}
                    {/* Wraps to a second line between facts, never inside one, so the import's age is never cut off. */}
                    <span className="mt-0.5 line-clamp-2 break-words text-xs text-secondary">
                      {s.display_name ? `${datasetTables(s)} · ` : ""}
                      {[`v${s.version}`, `${s.total_rows.toLocaleString()} rows`, relativeTime(s.created_at)].map((fact, i) => (
                        <React.Fragment key={i}>
                          {i > 0 && " · "}
                          <span className="whitespace-nowrap">{fact}</span>
                        </React.Fragment>
                      ))}
                    </span>
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
