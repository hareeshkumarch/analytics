"use client";

import { useCallback, useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { API_BASE, apiFetch } from "@/lib/api/client";
import type { DashboardListOut, DashboardOut, DashboardSummaryOut, PinListOut, PinOut } from "@/lib/api/types";
import { subscribeDashboardChanges } from "@/lib/sse";
import { useWorkspace, workspacePath } from "@/lib/workspace";

export const DEFAULT_DASHBOARD = "default";
export const MAX_DASHBOARD_NAME_CHARS = 120;

const NONE: DashboardSummaryOut[] = [];

export const dashboardPath = (dashboardId: string): string => `/dashboards/${encodeURIComponent(dashboardId)}`;

export const dashboardHref = (dashboard: Pick<DashboardSummaryOut, "dashboard_id" | "is_default">): string =>
  dashboard.is_default ? "/dashboard" : `/dashboard/${encodeURIComponent(dashboard.dashboard_id)}`;

export function useDashboards(): DashboardSummaryOut[] {
  const ws = useWorkspace();
  const query = useQuery({
    queryKey: ["dashboards", ws.id],
    queryFn: () => apiFetch<DashboardListOut>(ws.path("/dashboards")),
  });
  return query.data?.dashboards ?? NONE;
}

export function useDashboard(dashboardId: string) {
  const ws = useWorkspace();
  return useQuery({
    queryKey: ["dashboard", ws.id, dashboardId],
    queryFn: () => apiFetch<DashboardOut>(ws.path(dashboardPath(dashboardId))),
  });
}

export function useReloadDashboards() {
  const ws = useWorkspace();
  const qc = useQueryClient();
  return useCallback(
    () => Promise.all(["dashboards", "dashboard", "dashboard-versions", "pins"].map((key) => qc.invalidateQueries({ queryKey: [key, ws.id] }))),
    [qc, ws.id],
  );
}

export function useDashboardPins(
  dashboardId: string,
  tabId: string | null,
  options: { enabled: boolean; refetchInterval: (data?: PinListOut) => number | false },
) {
  const ws = useWorkspace();
  const params = new URLSearchParams({ dashboard_id: dashboardId, ...(tabId ? { tab_id: tabId } : {}) });
  return useQuery({
    queryKey: ["pins", ws.id, dashboardId, tabId],
    queryFn: () => apiFetch<PinListOut>(ws.path(`/pins?${params}`)),
    enabled: options.enabled,
    placeholderData: (previous, before) => {
      const [, , lastDashboard, lastTab] = before?.queryKey ?? [];
      return lastDashboard === dashboardId && (tabId === null || lastTab === null) ? previous : undefined;
    },
    refetchInterval: (query) => options.refetchInterval(query.state.data),
  });
}

export function mergePins(list: PinListOut, fresh: PinOut[], removed: string[]): PinListOut {
  const updated = new Map(fresh.map((pin) => [pin.pin_id, pin]));
  const gone = new Set(removed);
  return { ...list, pins: list.pins.filter((pin) => !gone.has(pin.pin_id)).map((pin) => updated.get(pin.pin_id) ?? pin) };
}

export function useDashboardChanges(dashboardId: string): boolean {
  const ws = useWorkspace();
  const qc = useQueryClient();
  const reload = useReloadDashboards();
  const [live, setLive] = useState(false);
  useEffect(() => {
    const key = ["pins", ws.id, dashboardId];
    const refetch = () => void qc.invalidateQueries({ queryKey: key });
    return subscribeDashboardChanges(`${API_BASE}${workspacePath(ws.id, `${dashboardPath(dashboardId)}/events`)}`, {
      onLive: setLive,
      onDashboard: () => void reload(),
      onGone: () => void reload(),
      onPins: ({ changed, removed }) => {
        const lists = qc.getQueriesData<PinListOut>({ queryKey: key }).map(([, list]) => list);
        const known = lists.length > 0 && lists.every((list) => list && changed.every((id) => list.pins.some((pin) => pin.pin_id === id)));
        if (!known) return refetch();
        const params = new URLSearchParams({ dashboard_id: dashboardId });
        for (const id of changed) params.append("pin_ids", id);
        const fresh = changed.length > 0 ? apiFetch<PinListOut>(workspacePath(ws.id, `/pins?${params}`)) : Promise.resolve({ pins: [] });
        void fresh.then((got) => qc.setQueriesData<PinListOut>({ queryKey: key }, (list) => (list ? mergePins(list, got.pins, removed) : list)), refetch);
      },
    });
  }, [qc, reload, ws.id, dashboardId]);
  return live;
}
