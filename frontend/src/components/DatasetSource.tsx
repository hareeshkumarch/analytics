import React from "react";
import { ConnectorLogo, logoIdForFamily } from "@/components/ConnectorLogo";
import { cx } from "@/components/styles";
import { familyLabel } from "@/lib/connectors";
import { datasetLabel, type SnapshotSummary } from "@/lib/workspace";

type DatasetSourceProps = {
  snapshot: Pick<SnapshotSummary, "tables" | "source_id" | "display_name" | "version" | "source_family">;
  className?: string;
};

export function DatasetSource({ snapshot, className }: DatasetSourceProps) {
  const label = `${datasetLabel(snapshot)} v${snapshot.version} · ${familyLabel(snapshot.source_family)}`;
  return (
    <span className={cx("inline-flex min-w-0 items-center gap-1.5", className)} title={label}>
      <ConnectorLogo id={logoIdForFamily(snapshot.source_family) ?? "uploaded_file"} size="xs" />
      <span className="truncate">{label}</span>
    </span>
  );
}
