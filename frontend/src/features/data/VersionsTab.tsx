import React from "react";
import { btnSm, cx } from "@/components/styles";
import { Badge } from "@/components/ui";
import { SnapshotSummary, relativeTime } from "@/lib/workspace";
import { DataTable, cellCls, rowCls } from "@/features/data/DataTable";

export function VersionsTab({
  snapshot,
  versions,
  onOpen,
}: {
  snapshot: SnapshotSummary;
  versions: SnapshotSummary[];
  onOpen: (snapshotId: string) => void;
}) {
  const sorted = [...versions].sort((a, b) => b.version - a.version);
  return (
    <div className="space-y-3">
      <p className="max-w-prose text-sm leading-relaxed text-body">
        {sorted.length === 1
          ? "This is the only version of this source. Adding the same source again makes a new version here; pinned answers keep the version they used."
          : `${sorted.length} versions of this source, newest first. An imported version is a read-only copy, kept as it was; a live version reads the database.`}
      </p>
      <DataTable
        label="Versions of this source"
        head={["Version", "Added", { label: "Rows", align: "right" }, "Tables", "Status", { label: "Open a version", srOnly: true }]}
        minWidth="sm:min-w-[620px]"
        stack
      >
        {sorted.map((s) => (
          <tr key={s.snapshot_id} className={rowCls}>
            <td data-stack-lead="" className={cx(cellCls, "font-medium text-ink")}>
              v{s.version}
              {s.live && <span className="font-normal text-secondary"> · live</span>}
            </td>
            <td data-label="Added" className={cx(cellCls, "whitespace-nowrap text-secondary")}>{relativeTime(s.created_at)}</td>
            <td data-label="Rows" className={cx(cellCls, "text-right tabular-nums")}>{s.total_rows.toLocaleString()}</td>
            <td data-label="Tables" data-stack-wide="" className={cx(cellCls, "max-w-[220px] truncate font-mono text-xs")} title={s.tables.join(", ")}>
              {s.tables.join(", ")}
            </td>
            <td data-label="Status" className={cellCls}>
              {s.approved ? (
                <Badge tone="ok" dot>
                  Approved
                </Badge>
              ) : (
                <Badge tone="warn" dot>
                  Needs approval
                </Badge>
              )}
            </td>
            <td data-stack-wide="" className={cellCls}>
              {s.snapshot_id === snapshot.snapshot_id ? (
                <span className="text-xs text-secondary">Viewing</span>
              ) : (
                <button type="button" className={btnSm.secondary} aria-label={`Open version ${s.version}`} onClick={() => onOpen(s.snapshot_id)}>
                  Open
                </button>
              )}
            </td>
          </tr>
        ))}
      </DataTable>
    </div>
  );
}
