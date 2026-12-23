import type { Polarity } from "@/lib/api/semantics";

export const RISE_OPTIONS: { value: Polarity; label: string }[] = [
  { value: "higher_is_better", label: "Good" },
  { value: "lower_is_better", label: "Bad" },
  { value: "neutral", label: "Neither" },
];

export function riseLabel(polarity: Polarity | undefined): string {
  return RISE_OPTIONS.find((option) => option.value === polarity)?.label ?? "";
}
