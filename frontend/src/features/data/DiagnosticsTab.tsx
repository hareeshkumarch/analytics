"use client";

import React from "react";
import { Details, Notice, Skeleton, btn } from "@/components/ui";
import { errorMessage } from "@/lib/api/client";
import { useSnapshotDiagnostics } from "@/lib/api/snapshots";
import { SnapshotSummary, formatBytes, useWorkspace } from "@/lib/workspace";
import { useWorkspaceSettings } from "@/lib/workspaceSettings";
import { capitalized } from "@/lib/scan";

const CONSISTENCY: Record<string, string> = {
  static_export: "Static export: a fixed copy of the file",
  repeatable_read: "Consistent: read in one repeatable-read transaction",
  live: "Live: every answer reads the database as it is then",
  best_effort_window: "Best effort: records read over a short time window",
};

function formatTime(iso: string | undefined, timeZone: string | undefined): string {
  const t = iso ? Date.parse(iso) : NaN;
  return Number.isNaN(t) ? "—" : new Date(t).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short", timeZone });
}

function duration(start: string | undefined, end: string | undefined): string {
  const ms = Date.parse(end ?? "") - Date.parse(start ?? "");
  if (!Number.isFinite(ms) || ms < 0) return "—";
  if (ms < 100) return "Under 0.1 s";
  return ms < 60_000 ? `${(ms / 1000).toFixed(1)} s` : `${Math.round(ms / 60_000)} min`;
}

const SEPARATORS: Record<string, string> = { ",": "Comma", ";": "Semicolon", "\t": "Tab", "|": "Pipe", " ": "Space" };

function sentence(id: string): string {
  return capitalized(id.replaceAll("_", " "));
}

function sourceFact(key: string, value: unknown): [string, string] {
  const label = key === "delimiter" ? "Separator" : sentence(key);
  const text = String(value);
  if (key === "delimiter") return [label, SEPARATORS[text] ?? `“${text}”`];
  if (typeof value === "boolean") return [label, value ? "Yes" : "No"];
  return [label, text];
}

function FactList({ facts }: { facts: [string, string][] }) {
  return (
    <dl className="grid grid-cols-1 gap-x-6 gap-y-3 sm:grid-cols-2">
      {facts.map(([label, value]) => (
        <div key={label} className="min-w-0">
          <dt className="text-xs text-secondary">{label}</dt>
          <dd className="mt-0.5 break-words text-sm text-ink">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

export function DiagnosticsTab({ snapshot }: { snapshot: SnapshotSummary }) {
  const query = useSnapshotDiagnostics(snapshot.snapshot_id);
  const ws = useWorkspace();
  const businessZone = useWorkspaceSettings(ws.id).data?.business_timezone;

  if (query.isLoading) return <Skeleton className="h-40" />;
  if (query.error || !query.data) {
    return (
      <Notice
        tone="err"
        title="Couldn't load extraction details"
        action={
          <button type="button" className={btn.secondary} onClick={() => void query.refetch()}>
            Try again
          </button>
        }
      >
        {errorMessage(query.error, "No details are available.")}
      </Notice>
    );
  }

  const data = query.data;
  const d = data.diagnostics;
  const level = data.consistency_level ?? "";
  const live = Boolean(snapshot.live);
  const facts: [string, string][] = [
    ["Consistency", CONSISTENCY[level] ?? (level ? sentence(level) : "—")],
    ["Rows", live ? `${data.total_rows.toLocaleString()} when it was connected` : data.total_rows.toLocaleString()],
  ];
  if (!live) facts.push(["Stored size", formatBytes(data.total_normalized_bytes)]);
  if (d && live) facts.push(["Connected", formatTime(d.extraction_started_at, businessZone)]);
  if (d && !live) {
    facts.push(
      ["Started", formatTime(d.extraction_started_at, businessZone)],
      ["Took", duration(d.extraction_started_at, d.extraction_completed_at)],
      ["Complete", d.is_complete === false ? "No, partial extraction" : "Yes"],
      ["Sampled", d.is_sampled ? "Yes, a sample of the source" : "No, every row"],
      ...Object.entries(d.source_summary ?? {})
        .filter(([key]) => key !== "family")
        .map(([key, value]) => sourceFact(key, value))
    );
  }
  const warnings = d?.warnings ?? [];
  const added = live ? "connection" : "import";
  const technical: [string, string][] = [
    ["Snapshot ID", snapshot.snapshot_id],
    ["Source ID", snapshot.source_id],
    ["Definitions ID", snapshot.semantic_version_id ?? "—"],
    ["Content SHA-256", snapshot.sha256 ?? "—"],
  ];

  return (
    <div className="space-y-4">
      {!data.available && (
        <Notice tone="info" title="No extraction details recorded">
          This snapshot was imported before extraction details were stored. Import the source again to record them.
        </Notice>
      )}
      <FactList facts={facts} />
      {d &&
        (warnings.length ? (
          <Notice tone="warn" title={warnings.length === 1 ? `One thing to know about this ${added}` : `${warnings.length} things to know about this ${added}`}>
            <ul className="list-disc space-y-1 pl-4">
              {warnings.map((w, i) => (
                <li key={i}>{typeof w === "string" ? w : JSON.stringify(w)}</li>
              ))}
            </ul>
          </Notice>
        ) : (
          <p className="text-sm text-secondary">{live ? "Connected with nothing to warn about." : "The import finished with no warnings."}</p>
        ))}
      <Details summary="Technical details">
        <div className="font-mono text-xs">
          <FactList facts={technical} />
        </div>
      </Details>
    </div>
  );
}
