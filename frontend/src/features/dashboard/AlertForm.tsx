"use client";

import React, { useEffect, useRef, useState } from "react";
import type { PinOut, UpdatePinRequest } from "@/lib/api/types";
import { RichSelect, type RichOption } from "@/components/RichSelect";
import { Spinner, btn, cx, inputCls } from "@/components/ui";
import { figureAffixes, formatNumber, shownHeadline } from "@/features/dashboard/cards";
import { readAmount } from "@/lib/money";

type Alert = NonNullable<UpdatePinRequest["alert"]>;

const DIRECTION_OPTIONS: RichOption[] = [
  { value: "above", label: "Goes above", sublabel: "Flag the card when the headline figure is higher" },
  { value: "below", label: "Goes below", sublabel: "Flag the card when the headline figure is lower" },
];

export function AlertForm({
  pin,
  saving,
  onSave,
  onCancel,
}: {
  pin: PinOut;
  saving: boolean;
  onSave: (alert: Alert) => void;
  onCancel: () => void;
}) {
  const [direction, setDirection] = useState<Alert["direction"]>(pin.alert?.direction === "below" ? "below" : "above");
  const [value, setValue] = useState(pin.alert ? String(pin.alert.value) : "");
  const [error, setError] = useState<string | null>(null);
  const valueRef = useRef<HTMLInputElement>(null);
  const sign = figureAffixes(shownHeadline(pin)).prefix;

  useEffect(() => {
    const id = window.requestAnimationFrame(() => valueRef.current?.focus());
    return () => window.cancelAnimationFrame(id);
  }, []);

  function save(e: React.FormEvent) {
    e.preventDefault();
    const threshold = readAmount(value);
    if (threshold === null) {
      setError("Enter a numeric threshold value.");
      valueRef.current?.focus();
      return;
    }
    setError(null);
    onSave({ direction, value: threshold });
  }

  return (
    <form
      noValidate
      className="flex flex-wrap items-end gap-2 border-t border-border pt-3"
      aria-label={`Alert for ${pin.title}`}
      onSubmit={save}
    >
      <div className="w-44">
        <RichSelect
          label="Flag this card when it"
          value={direction}
          options={DIRECTION_OPTIONS}
          onChange={(v) => setDirection(v === "below" ? "below" : "above")}
        />
      </div>
      <label className="flex min-w-[8rem] flex-1 flex-col gap-1 text-sm text-body">
        Value
        <span className="relative block">
          {sign && (
            <span aria-hidden="true" className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-base text-secondary">
              {sign.trim()}
            </span>
          )}
          <input
            ref={valueRef}
            type="number"
            step="any"
            inputMode="decimal"
            required
            aria-invalid={Boolean(error)}
            value={value}
            onChange={(e) => {
              setValue(e.target.value);
              if (error) setError(null);
            }}
            placeholder={pin.headline_value != null ? `Now ${formatNumber(pin.headline_value)}` : "e.g. 5000"}
            className={cx(inputCls, "w-full min-w-0", sign && "pl-7", error && "border-err")}
          />
        </span>
      </label>
      <button type="submit" className={btn.primary} disabled={saving || value.trim() === ""}>
        {saving && <Spinner />}
        Save alert
      </button>
      <button type="button" className={btn.secondary} onClick={onCancel}>
        Cancel
      </button>
      {error && (
        <p role="alert" className="basis-full text-xs text-err">
          {error}
        </p>
      )}
      <p className="basis-full text-xs text-secondary">
        {pin.headline_value != null
          ? "Compared with the headline figure each time this answer re-runs."
          : "This answer has no headline figure yet, so the alert can't be checked until a re-run produces one."}
      </p>
    </form>
  );
}
