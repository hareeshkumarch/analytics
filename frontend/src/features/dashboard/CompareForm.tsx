"use client";

import React, { useState } from "react";
import type { CardCompareIn, CardKpiOut } from "@/lib/api/types";
import { RichSelect, type RichOption } from "@/components/RichSelect";
import { Spinner, btn, inputCls } from "@/components/ui";

type CompareMode = CardCompareIn["mode"];

const MODES: (RichOption & { value: CompareMode })[] = [
  { value: "answer", label: "The dates in the answer", sublabel: "What the question compared it with" },
  { value: "previous_period", label: "The period before", sublabel: "As many days as this period has had so far" },
  { value: "previous_year", label: "A year earlier", sublabel: "The same dates last year" },
  { value: "baseline", label: "Dates I choose", sublabel: "Such as a launch week, the same every time" },
  { value: "none", label: "Nothing", sublabel: "Only the figure and its trend" },
];

export function CompareForm({
  title,
  kpi,
  saving,
  onSave,
  onCancel,
}: {
  title: string;
  kpi: CardKpiOut;
  saving: boolean;
  onSave: (compare: CardCompareIn) => void;
  onCancel: () => void;
}) {
  const [mode, setMode] = useState<CompareMode>(kpi.compare);
  const [start, setStart] = useState(kpi.previous?.start ?? "");
  const [end, setEnd] = useState(kpi.previous?.end ?? "");
  const [error, setError] = useState<string | null>(null);

  function save(e: React.FormEvent) {
    e.preventDefault();
    if (mode !== "baseline") return onSave({ mode });
    if (!start || !end) return setError("Choose the first and the last day to compare with.");
    if (start > end) return setError("The first day comes after the last.");
    onSave({ mode, start, end });
  }

  return (
    <form
      noValidate
      className="flex flex-wrap items-end gap-2 border-t border-border pt-3"
      aria-label={`Comparison for ${title}`}
      onSubmit={save}
    >
      <div className="min-w-[13rem] flex-1">
        <RichSelect
          label="Compare with"
          value={mode}
          options={MODES.filter((option) => option.value !== "answer" || kpi.answer_compared)}
          onChange={(value) => {
            setMode(value as CompareMode);
            setError(null);
          }}
        />
      </div>
      {mode === "baseline" &&
        ([
          ["First day", start, setStart],
          ["Last day", end, setEnd],
        ] as const).map(([label, value, change]) => (
          <label key={label} className="flex min-w-[8rem] flex-1 flex-col gap-1 text-sm text-body">
            {label}
            <input
              type="date"
              value={value}
              aria-invalid={Boolean(error)}
              className={inputCls}
              onChange={(e) => {
                change(e.target.value);
                setError(null);
              }}
            />
          </label>
        ))}
      <button type="submit" className={btn.primary} disabled={saving}>
        {saving && <Spinner />}
        Save
      </button>
      <button type="button" className={btn.secondary} onClick={onCancel}>
        Cancel
      </button>
      {error && (
        <p role="alert" className="basis-full text-xs text-err">
          {error}
        </p>
      )}
    </form>
  );
}
