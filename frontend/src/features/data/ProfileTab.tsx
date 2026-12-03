"use client";

import React from "react";
import { Notice, Skeleton, btn, cx } from "@/components/ui";
import { errorHint, errorMessage } from "@/lib/api/client";
import { useSnapshotProfile } from "@/lib/api/snapshots";
import type { ColumnDetail, SnapshotSummary } from "@/lib/workspace";
import { DataTable, cellCls, rowCls } from "@/features/data/DataTable";
import { dateFormats, dateUnit } from "@/lib/chart";

const TYPE_WORDS: Record<string, string> = {
  integer: "Whole number",
  bigint: "Whole number",
  int: "Whole number",
  decimal: "Number",
  numeric: "Number",
  double: "Number",
  float: "Number",
  real: "Number",
  date: "Date",
  timestamp: "Date and time",
  datetime: "Date and time",
  boolean: "Yes or no",
  bool: "Yes or no",
  text: "Text",
  string: "Text",
  varchar: "Text",
};

/** A column's kind in words ("Number · INR", "Text · leading zeros kept"), and whether it has a meaningful range. */
function typeOf(c: ColumnDetail | undefined): { text: string; ranged: boolean } {
  if (!c) return { text: "—", ranged: false };
  const base = c.type.toLowerCase().replace(/\(.*$/, "");
  const word = TYPE_WORDS[base] ?? c.type;
  const ranged = ["Whole number", "Number", "Date", "Date and time"].includes(word);
  return { text: [word, c.currency, c.leading_zero_id && "leading zeros kept", c.note].filter(Boolean).join(" · "), ranged };
}

export function ProfileTab({ snapshot, table }: { snapshot: SnapshotSummary; table: string }) {
  const profile = useSnapshotProfile(snapshot.snapshot_id, table);
  const details = snapshot.table_details?.find((t) => t.name === table);
  const types = new Map((details?.columns ?? []).map((c) => [c.name, c]));

  if (profile.isLoading) return <Skeleton className="h-40" />;
  if (profile.error || !profile.data) {
    return (
      <Notice
        tone="err"
        title="Couldn't profile this table"
        action={
          <button type="button" className={btn.secondary} onClick={() => void profile.refetch()}>
            Try again
          </button>
        }
      >
        {errorMessage(profile.error, "No profile is available.")} {errorHint(profile.error)}
      </Notice>
    );
  }

  const columns = profile.data.columns;
  return (
    <div className="space-y-3">
      <p className="text-sm text-body">
        {columns.length} column{columns.length === 1 ? "" : "s"}
        {details ? ` · ${details.row_count.toLocaleString()} rows` : ""}
      </p>
      {columns.some((c) => c.is_sampled) && (
        <Notice tone="info" title="Sampled statistics">
          This snapshot holds a sample of the source, so these counts describe the sample.
        </Notice>
      )}
      <DataTable
        label={`Column profile of ${table}`}
        head={[
          "Column",
          "Kind",
          { label: "Empty", align: "right" },
          { label: "Different values", align: "right" },
          { label: "Repeated", align: "right" },
          "Range",
        ]}
        minWidth="sm:min-w-[700px]"
        stack
      >
        {columns.map((c) => {
          const kind = typeOf(types.get(c.column_name));
          // A range says something for numbers and dates; for text it would only be the first and last word A to Z.
          const ends = kind.ranged && c.min_value !== null && c.max_value !== null ? [c.min_value, c.max_value] : null;
          const unit = ends ? dateUnit(ends) : null;
          const shown = ends && unit ? ends.map(dateFormats(unit, ends).medium) : ends;
          const range = shown ? (shown[0] === shown[1] ? shown[0] : `${shown[0]} to ${shown[1]}`) : null;
          return (
            <tr key={c.column_name} className={rowCls}>
              <td data-stack-lead="" className={cx(cellCls, "font-mono text-sm text-ink")}>{c.column_name}</td>
              <td data-label="Kind" className={cx(cellCls, "text-secondary")}>{kind.text}</td>
              <td data-label="Empty" className={cx(cellCls, "text-right tabular-nums")}>{c.null_count.toLocaleString()}</td>
              <td data-label="Different values" className={cx(cellCls, "text-right tabular-nums")}>{c.distinct_count.toLocaleString()}</td>
              <td data-label="Repeated" className={cx(cellCls, "text-right tabular-nums")}>{c.duplicate_count.toLocaleString()}</td>
              <td data-label="Range" className={cx(cellCls, "max-w-[220px] truncate tabular-nums", range ? "text-body" : "text-secondary")} title={range ?? undefined}>
                {range ?? "—"}
              </td>
            </tr>
          );
        })}
      </DataTable>
    </div>
  );
}
