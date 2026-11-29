"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiFetch } from "@/lib/api/client";
import { workspacePath } from "@/lib/workspace";
import type { UpdateWorkspaceSettingsRequest, WorkspaceSettingsOut } from "@/lib/api/types";

// Chrome and Edge still list these zones under names that have since changed, so a search for "Kolkata" or
// "Kyiv" found nothing. Show today's names; the server knows both spellings.
const RENAMED_ZONES: Record<string, string> = {
  "Africa/Asmera": "Africa/Asmara",
  "America/Coral_Harbour": "America/Atikokan",
  "America/Godthab": "America/Nuuk",
  "Asia/Calcutta": "Asia/Kolkata",
  "Asia/Katmandu": "Asia/Kathmandu",
  "Asia/Rangoon": "Asia/Yangon",
  "Asia/Saigon": "Asia/Ho_Chi_Minh",
  "Atlantic/Faeroe": "Atlantic/Faroe",
  "Europe/Kiev": "Europe/Kyiv",
  "Pacific/Enderbury": "Pacific/Kanton",
  "Pacific/Ponape": "Pacific/Pohnpei",
  "Pacific/Truk": "Pacific/Chuuk",
};

export function currentZoneName(zone: string): string {
  return RENAMED_ZONES[zone] ?? zone;
}

/** The time zone of the computer the page is open on, under today's name. */
export function deviceTimeZone(): string | undefined {
  try {
    const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    return zone ? currentZoneName(zone) : undefined;
  } catch {
    return undefined;
  }
}

/** UTC first, then the saved zone and this device's zone, so the likely choices are at the top. */
export function timeZoneOptions(current: string | undefined): string[] {
  const zones = typeof Intl.supportedValuesOf === "function" ? Intl.supportedValuesOf("timeZone") : [];
  const device = deviceTimeZone();
  return Array.from(
    new Set(["UTC", ...(current ? [current] : []), ...(device ? [device] : []), ...zones.map(currentZoneName)]),
  );
}

export function useWorkspaceSettings(workspaceId: string) {
  const qc = useQueryClient();
  const key = ["workspace-settings", workspaceId];
  const query = useQuery({
    queryKey: key,
    queryFn: () => apiFetch<WorkspaceSettingsOut>(workspacePath(workspaceId, "/settings")),
  });
  const mutation = useMutation({
    mutationFn: (body: UpdateWorkspaceSettingsRequest) =>
      apiFetch<WorkspaceSettingsOut>(workspacePath(workspaceId, "/settings"), { method: "PUT", body: JSON.stringify(body) }),
    onSuccess: (next) => qc.setQueryData(key, next),
  });
  return { ...query, save: mutation.mutate, saving: mutation.isPending };
}
