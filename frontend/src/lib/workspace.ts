"use client";

import { useQuery } from "@tanstack/react-query";
import { ApiError, apiFetch } from "@/lib/api/client";
import { dateFormats } from "@/lib/chart";
import type { ColumnDetailOut, ProvidersOut, SignInStatusOut, SnapshotOut } from "@/lib/api/types";

export function workspacePath(workspaceId: string, path: string): string {
  return `/workspaces/${encodeURIComponent(workspaceId)}${path}`;
}

const WORKSPACE_ID = "default";

export function useWorkspace() {
  return { id: WORKSPACE_ID, path: (p: string) => workspacePath(WORKSPACE_ID, p) };
}

export function useCanEdit(): boolean {
  const ws = useWorkspace();
  const status = useQuery({ queryKey: ["sign-in-status"], queryFn: () => apiFetch<SignInStatusOut>("/auth/status"), staleTime: 60_000, retry: false });
  return !status.data?.sign_in_required || status.data.user?.roles?.[ws.id] !== "viewer";
}

export interface RunLimits {
  total_model_attempts: number;
  max_replans: number;
  active_seconds: number;
}

interface HealthResponse {
  status: string;
  connectors: string[];
  live_connectors?: string[];
  database_ports?: Record<string, number[]>;
  providers: string[];
  limits?: Record<string, number>;
  run_limits?: Record<string, RunLimits>;
  input_limits?: { max_question_chars: number; max_clarification_chars: number; max_pin_title_chars: number };
}

export function useHealth() {
  return useQuery({
    queryKey: ["health"],
    queryFn: () => apiFetch<HealthResponse>("/health"),
    staleTime: 5 * 60 * 1000,
    refetchInterval: (query) => (isApiUnreachable(query.state.error) ? 10_000 : false),
  });
}

export function isApiUnreachable(error: unknown): boolean {
  return (
    error instanceof ApiError &&
    (error.isNetwork || error.status >= 500 || (error.status === 404 && !error.jsonBody))
  );
}

export function useReady() {
  return useQuery({
    queryKey: ["ready"],
    queryFn: () => apiFetch<{ status: string }>("/ready"),
    staleTime: 60_000,
    retry: false,
    refetchInterval: (query) => (isApiUnreachable(query.state.error) ? 10_000 : 60_000),
  });
}

export function useServerDown(): boolean {
  const healthError = useHealth().error;
  const readyError = useReady().error;
  return isApiUnreachable(healthError) || isApiUnreachable(readyError);
}

export type ColumnDetail = ColumnDetailOut;

export type SnapshotSummary = SnapshotOut;

export function rowCount(s: Pick<SnapshotSummary, "total_rows" | "table_details">): string {
  const estimated = (s.table_details ?? []).some((table) => table.row_count_estimated);
  return `${estimated ? "about " : ""}${s.total_rows.toLocaleString()} rows`;
}

export function dataThrough(day: string): string {
  return `data through ${dateFormats("day", [day]).medium(day)}`;
}

function createdTime(s: SnapshotSummary): number {
  const t = s.created_at ? Date.parse(s.created_at) : NaN;
  return Number.isNaN(t) ? -Infinity : t;
}

export function sortSnapshotsNewestFirst<T extends SnapshotSummary>(list: T[]): T[] {
  return list
    .map((item, index) => ({ item, index }))
    .sort((a, b) => {
      const diff = createdTime(b.item) - createdTime(a.item);
      if (diff !== 0 && Number.isFinite(diff)) return diff;
      if (createdTime(a.item) === -Infinity && createdTime(b.item) !== -Infinity) return 1;
      if (createdTime(b.item) === -Infinity && createdTime(a.item) !== -Infinity) return -1;
      return a.index - b.index;
    })
    .map(({ item }) => item);
}

export function datasetTables(s: Pick<SnapshotSummary, "tables" | "source_id">): string {
  if (!s.tables.length) return s.source_id;
  return s.tables.length === 1 ? s.tables[0] : `${s.tables[0]} +${s.tables.length - 1} more`;
}

export function datasetLabel(s: Pick<SnapshotSummary, "tables" | "source_id" | "display_name">): string {
  return s.display_name?.trim() || datasetTables(s);
}

function selectSortedSnapshots<T extends SnapshotSummary>(data: { snapshots: T[] }): { snapshots: T[] } {
  return { snapshots: sortSnapshotsNewestFirst(data.snapshots ?? []) };
}

export function useSnapshots<T extends SnapshotSummary = SnapshotSummary>() {
  const ws = useWorkspace();
  return useQuery({
    queryKey: ["snapshots", ws.id],
    queryFn: () => apiFetch<{ snapshots: T[] }>(ws.path("/snapshots")),
    select: selectSortedSnapshots<T>,
  });
}

type ProvidersResponse = ProvidersOut;

export function useProviders() {
  const ws = useWorkspace();
  return useQuery({
    queryKey: ["providers", ws.id],
    queryFn: () => apiFetch<ProvidersResponse>(ws.path("/providers")),
  });
}

export function relativeTime(iso?: string | null): string {
  if (!iso) return "—";
  const then = Date.parse(iso);
  if (Number.isNaN(then)) return "—";
  const minutes = Math.round((Date.now() - then) / 60000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  const days = Math.round(hours / 24);
  if (days < 7) return `${days} d ago`;
  const sameYear = new Date(then).getFullYear() === new Date().getFullYear();
  return new Date(then).toLocaleDateString(undefined, { month: "short", day: "numeric", ...(sameYear ? {} : { year: "numeric" }) });
}

export function formatBytes(bytes: number | null | undefined): string {
  if (bytes == null || !Number.isFinite(bytes)) return "—";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(bytes < 10 * 1024 ? 1 : 0)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(bytes < 10 * 1024 * 1024 ? 1 : 0)} MB`;
}

export { KNOWN_PROVIDER_COUNT, humanize, providerLabel } from "@/lib/names";
