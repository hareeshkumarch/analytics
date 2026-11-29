"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiFetch } from "@/lib/api/client";
import { workspacePath } from "@/lib/workspace";
import type { RichOption } from "@/components/RichSelect";
import type { RoutingPolicyOut, RoutingPreset, UpdateRoutingRequest } from "@/lib/api/types";

export type { RoutingPreset } from "@/lib/api/types";
export type RoutingPolicy = RoutingPolicyOut;

// In plain words: the people choosing here shouldn't need to know what a token, a route or a context window is.
export const PRESET_OPTIONS: RichOption[] = [
  { value: "balanced", label: "Balanced", sublabel: "A good mix of cost and speed", badge: "Recommended" },
  { value: "cost", label: "Lower cost", sublabel: "Uses the cheapest models that can do the job" },
  { value: "latency", label: "Faster", sublabel: "Uses the models that answer quickest" },
  { value: "quality", label: "Higher quality", sublabel: "Uses the strongest models; slower and costs more" },
];

/** The preset as Settings names it, for the short "Prefer" link under the question box. */
export const PRESET_SUMMARY: Record<RoutingPreset, string> = {
  balanced: "Balanced",
  cost: "Lower cost",
  latency: "Faster",
  quality: "Higher quality",
};

export function useRoutingPolicy(workspaceId: string) {
  const qc = useQueryClient();
  const key = ["routing", workspaceId];

  const query = useQuery({
    queryKey: key,
    queryFn: () => apiFetch<RoutingPolicy>(workspacePath(workspaceId, "/routing")),
  });

  const mutation = useMutation({
    mutationFn: (
      patch: Partial<Pick<RoutingPolicy, "preset" | "fallback_enabled" | "role_routes" | "hard_cost_ceiling_usd">>
    ) => {
      const current = qc.getQueryData<RoutingPolicy>(key) ?? query.data;
      if (!current) throw new Error("Routing policy not loaded yet");
      const body: UpdateRoutingRequest = {
        expected_version: current.policy_version,
        preset: patch.preset ?? current.preset,
        fallback_enabled: patch.fallback_enabled ?? current.fallback_enabled,
        ...(patch.role_routes !== undefined ? { role_routes: patch.role_routes } : {}),
        ...(patch.hard_cost_ceiling_usd !== undefined
          ? { hard_cost_ceiling_usd: patch.hard_cost_ceiling_usd }
          : {}),
      };
      return apiFetch<RoutingPolicy>(workspacePath(workspaceId, "/routing"), {
        method: "PUT",
        body: JSON.stringify(body),
      });
    },
    onSuccess: (next) => qc.setQueryData(key, next),
    onError: () => qc.invalidateQueries({ queryKey: key }),
  });

  return { ...query, update: mutation.mutate, updating: mutation.isPending, updateError: mutation.error };
}
