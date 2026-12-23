"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiFetch } from "@/lib/api/client";
import { allDigits } from "@/lib/scan";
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

function gmtOffset(name: string): number | null {
  const sign = name[3];
  if (!name.startsWith("GMT") || (sign !== "+" && sign !== "-")) return null;
  const [hours, minutes = "00", ...rest] = name.slice(4).split(":");
  if (rest.length || !allDigits(hours) || hours.length > 2 || !allDigits(minutes) || minutes.length !== 2) return null;
  return (sign === "-" ? -1 : 1) * (Number(hours) * 60 + Number(minutes));
}

/** Minutes to add to UTC to get the zone's clock at a moment ("Asia/Kolkata" → 330), or null for an unknown zone. */
export function zoneOffsetMinutes(zone: string, at = new Date()): number | null {
  try {
    const name = new Intl.DateTimeFormat("en-US", { timeZone: zone, timeZoneName: "longOffset" }).formatToParts(at).find((p) => p.type === "timeZoneName")?.value ?? "";
    if (name === "GMT") return 0;
    return gmtOffset(name);
  } catch {
    return null;
  }
}

function offsetText(minutes: number): string {
  if (minutes === 0) return "GMT";
  const abs = Math.abs(minutes);
  return `GMT${minutes < 0 ? "−" : "+"}${Math.floor(abs / 60)}${abs % 60 ? `:${String(abs % 60).padStart(2, "0")}` : ""}`;
}

const zoneNames = new Map<string, { label: string; sublabel?: string }>();

/** A zone as people say it: "Kolkata (GMT+5:30)", with its name, "India Standard Time", to go beside it. */
export function zoneName(zone: string): { label: string; sublabel?: string } {
  const known = zoneNames.get(zone);
  if (known) return known;
  const offset = zoneOffsetMinutes(zone);
  let generic: string | undefined;
  try {
    generic = new Intl.DateTimeFormat(undefined, { timeZone: zone, timeZoneName: "longGeneric" }).formatToParts(new Date()).find((p) => p.type === "timeZoneName")?.value;
  } catch {
    generic = undefined;
  }
  const place = zonePlace(zone);
  const named = {
    label: offset === null || zone === "UTC" ? place : `${place} (${offsetText(offset)})`,
    sublabel: generic && !generic.startsWith("GMT") && generic !== place ? generic : undefined,
  };
  zoneNames.set(zone, named);
  return named;
}

export function zonePlace(zone: string): string {
  return zone === "UTC" ? "UTC" : zone.split("/").pop()!.replaceAll("_", " ");
}

/** Names every zone in slices of a few milliseconds, so building ~400 labels never holds up the page. */
export function warmZoneNames(zones: string[], onDone: () => void): () => void {
  let next = 0;
  const step = () => {
    const until = performance.now() + 25;
    while (next < zones.length && performance.now() < until) zoneName(zones[next++]);
    if (next < zones.length) timer = setTimeout(step, 0);
    else onDone();
  };
  let timer = setTimeout(step, 0);
  return () => clearTimeout(timer);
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
