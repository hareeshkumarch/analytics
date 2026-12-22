"use client";

import { useCallback } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { apiFetch } from "@/lib/api/client";
import type { DashboardListOut, DashboardOut, DashboardSummaryOut, PinListOut } from "@/lib/api/types";
import { useWorkspace } from "@/lib/workspace";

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
