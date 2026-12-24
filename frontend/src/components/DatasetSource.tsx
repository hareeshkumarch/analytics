import React from "react";
import { ConnectorLogo, logoIdForFamily } from "@/components/ConnectorLogo";
import { cx } from "@/components/styles";
import { familyLabel } from "@/lib/connectors";
import { dataThrough, datasetLabel, type SnapshotSummary } from "@/lib/workspace";

type DatasetSourceProps = {
  snapshot: Pick<SnapshotSummary, "tables" | "source_id" | "display_name" | "version" | "source_family" | "data_through" | "live">;
  className?: string;
};

export function DatasetSource({ snapshot, className }: DatasetSourceProps) {
  const label = `${datasetLabel(snapshot)} v${snapshot.version} · ${familyLabel(snapshot.source_family)}`;
  return (
    <span className={cx("inline-flex min-w-0 items-center gap-1.5", className)} title={label}>
      <ConnectorLogo id={logoIdForFamily(snapshot.source_family) ?? "uploaded_file"} size="xs" />
      <span className="truncate">{label}</span>
      {snapshot.live && <span className="whitespace-nowrap">· live</span>}
      {snapshot.data_through && <span className="whitespace-nowrap">· {dataThrough(snapshot.data_through)}</span>}
    </span>
  );
}
