"use client";

import { words } from "@/lib/scan";
import React, { useId, useMemo, useState } from "react";
import { RichSelect } from "@/components/RichSelect";
import { btn, cx, inputCls } from "@/components/ui";
import { RISE_OPTIONS } from "@/features/data/polarity";
import type { FilterOp, MetricFilter, MetricFunc, NewMetric, Polarity } from "@/lib/api/semantics";
import type { SnapshotSummary } from "@/lib/workspace";

export type TableDetail = NonNullable<SnapshotSummary["table_details"]>[number];

/** "count_rows" is shown as its own choice; it is stored as count over "*". */
type Calculation = MetricFunc | "count_rows";

const CALCULATIONS: { value: Calculation; label: string; numericOnly?: boolean }[] = [
  { value: "sum", label: "Total (sum)", numericOnly: true },
  { value: "avg", label: "Average", numericOnly: true },
  { value: "min", label: "Smallest value" },
  { value: "max", label: "Largest value" },
  { value: "count_rows", label: "Number of rows" },
  { value: "count", label: "Number of filled values" },
  { value: "count_distinct", label: "Number of different values" },
];

const OPERATORS: { value: FilterOp; label: string }[] = [
  { value: "eq", label: "is" },
  { value: "neq", label: "is not" },
  { value: "gt", label: "is greater than" },
  { value: "gte", label: "is at least" },
  { value: "lt", label: "is less than" },
  { value: "lte", label: "is at most" },
  { value: "in", label: "is one of" },
  { value: "is_null", label: "is empty" },
  { value: "is_not_null", label: "is not empty" },
];
const NO_VALUE: FilterOp[] = ["is_null", "is_not_null"];
const MAX_CONDITIONS = 3;
const JUDGED_EACH_TIME = { value: "", label: "Judge it each time", sublabel: "Decided from what each question asks" };
const NUMERIC_TYPES = ["int", "decimal", "float", "double", "numeric", "real"];

const isNumericType = (type: string | undefined) => NUMERIC_TYPES.some((kind) => (type ?? "").toLowerCase().includes(kind));

interface Condition {
  field_id: string;
  op: FilterOp;
  value: string;
}

function typedValue(raw: string, numeric: boolean): string | number {
  const text = raw.trim();
  return numeric && text !== "" && Number.isFinite(Number(text.replaceAll(",", ""))) ? Number(text.replaceAll(",", "")) : text;
}

function quote(value: string | number): string {
  return typeof value === "number" ? String(value) : `'${value.replaceAll("'", "''")}'`;
}

/** The same readable form the server stores (semantic_metrics.readable_expression), for rows not yet saved. */
export function previewExpression(metric: NewMetric): string {
  const base =
    metric.field_id === "*"
      ? "COUNT(*)"
      : metric.func === "count_distinct"
        ? `COUNT(DISTINCT ${metric.field_id})`
        : `${metric.func.toUpperCase()}(${metric.field_id})`;
  const conditions = metric.filters.map((f) => {
    if (f.op === "is_null") return `${f.field_id} IS NULL`;
    if (f.op === "is_not_null") return `${f.field_id} IS NOT NULL`;
    if (f.op === "in" && Array.isArray(f.value)) return `${f.field_id} IN (${f.value.map(quote).join(", ")})`;
    const symbol = { eq: "=", neq: "!=", gt: ">", gte: ">=", lt: "<", lte: "<=" }[f.op as "eq"];
    return `${f.field_id} ${symbol} ${quote(f.value as string | number)}`;
  });
  return conditions.length ? `${base} WHERE ${conditions.join(" AND ")}` : base;
}

/**
 * Define a metric from one column (or a row count) with optional conditions, e.g. Net sales = total of amount where
 * status is paid. It joins the draft and is checked by the server against the dataset when the draft is saved.
 */
export function AddMetricForm({ tables, onAdd }: { tables: TableDetail[]; onAdd: (metric: NewMetric) => void }) {
  const id = useId();
  const [name, setName] = useState("");
  const [table, setTable] = useState(tables[0]?.name ?? "");
  const [calculation, setCalculation] = useState<Calculation>("sum");
  const [field, setField] = useState("");
  const [conditions, setConditions] = useState<Condition[]>([]);
  const [currency, setCurrency] = useState("");
  const [polarity, setPolarity] = useState("");
  const [error, setError] = useState<string | null>(null);

  const columns = useMemo(() => tables.find((t) => t.name === table)?.columns ?? [], [tables, table]);
  const typeOf = (column: string) => columns.find((c) => c.name === column)?.type;
  const calc = CALCULATIONS.find((c) => c.value === calculation)!;
  const fieldOptions = columns
    .filter((c) => !calc.numericOnly || isNumericType(c.type))
    .map((c) => ({ value: c.name, label: c.name, sublabel: c.type }));

  function reset() {
    setName("");
    setField("");
    setConditions([]);
    setCurrency("");
    setPolarity("");
    setError(null);
  }

  function add() {
    const displayName = words(name).join(" ");
    if (!displayName) return setError("Give the metric a name.");
    if (calculation !== "count_rows" && !field) return setError("Choose the column to calculate from.");
    const filters: MetricFilter[] = [];
    for (const c of conditions) {
      if (!c.field_id) return setError("Choose a column for each condition, or remove it.");
      const numeric = isNumericType(typeOf(c.field_id));
      if (NO_VALUE.includes(c.op)) filters.push({ field_id: c.field_id, op: c.op });
      else if (c.op === "in") {
        const values = c.value.split(",").map((v) => typedValue(v, numeric)).filter((v) => v !== "");
        if (!values.length) return setError(`Enter one or more values for ${c.field_id}, separated by commas.`);
        filters.push({ field_id: c.field_id, op: "in", value: values });
      } else {
        if (!c.value.trim()) return setError(`Enter a value for ${c.field_id}.`);
        filters.push({ field_id: c.field_id, op: c.op, value: typedValue(c.value, numeric) });
      }
    }
    onAdd({
      display_name: displayName,
      table,
      func: calculation === "count_rows" ? "count" : calculation,
      field_id: calculation === "count_rows" ? "*" : field,
      filters,
      currency: currency.trim() || null,
      ...(polarity ? { polarity: polarity as Polarity } : {}),
    });
    reset();
  }

  const updateCondition = (index: number, patch: Partial<Condition>) =>
    setConditions((prev) => prev.map((c, i) => (i === index ? { ...c, ...patch } : c)));

  return (
    <section aria-labelledby={`${id}-title`} className="space-y-3 rounded-lg border border-border bg-panel/40 p-4">
      <div>
        <h3 id={`${id}-title`} className="text-sm font-semibold text-ink">
          Add a metric
        </h3>
        <p className="mt-0.5 text-xs text-secondary">
          Define it once and Ask computes it exactly this way, e.g. Net sales = total of amount where status is paid.
        </p>
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="block space-y-1.5">
          <span className="block text-sm font-medium text-body">Name</span>
          <input value={name} onChange={(e) => setName(e.target.value)} maxLength={120} placeholder="e.g. Net sales" className={inputCls} />
        </label>
        {tables.length > 1 && (
          <RichSelect
            label="Table"
            value={table}
            options={tables.map((t) => ({ value: t.name, label: t.name, sublabel: `${t.row_count.toLocaleString()} rows` }))}
            onChange={(v) => {
              setTable(v);
              setField("");
              setConditions([]);
            }}
          />
        )}
        <RichSelect
          label="Calculation"
          value={calculation}
          options={CALCULATIONS.map((c) => ({ value: c.value, label: c.label }))}
          onChange={(v) => {
            const next = v as Calculation;
            setCalculation(next);
            const nextCalc = CALCULATIONS.find((c) => c.value === next);
            if (nextCalc?.numericOnly && field && !isNumericType(typeOf(field))) setField("");
          }}
        />
        {calculation !== "count_rows" && (
          <RichSelect
            label="Column"
            value={field}
            placeholder={fieldOptions.length ? "Choose a column" : "No number columns in this table"}
            options={fieldOptions}
            searchable={fieldOptions.length > 8}
            onChange={setField}
          />
        )}
        <label className="block space-y-1.5">
          <span className="block text-sm font-medium text-body">Currency (optional)</span>
          <input
            value={currency}
            onChange={(e) => setCurrency(e.target.value)}
            maxLength={16}
            placeholder="e.g. INR"
            className={cx(inputCls, "font-mono uppercase")}
          />
        </label>
        <RichSelect label="If it goes up" value={polarity} options={[JUDGED_EACH_TIME, ...RISE_OPTIONS]} onChange={setPolarity} />
      </div>

      {conditions.length > 0 && (
        <fieldset className="space-y-2">
          <legend className="mb-1.5 text-sm font-medium text-body">Only count rows where</legend>
          {conditions.map((c, i) => (
            <div key={i} className="grid items-end gap-2 sm:grid-cols-[1fr_1fr_1fr_auto]">
              <RichSelect
                ariaLabel={`Condition ${i + 1} column`}
                value={c.field_id}
                placeholder="Column"
                options={columns.map((col) => ({ value: col.name, label: col.name, sublabel: col.type }))}
                onChange={(v) => updateCondition(i, { field_id: v })}
              />
              <RichSelect
                ariaLabel={`Condition ${i + 1} operator`}
                value={c.op}
                options={OPERATORS}
                onChange={(v) => updateCondition(i, { op: v as FilterOp })}
              />
              {NO_VALUE.includes(c.op) ? (
                <span aria-hidden="true" />
              ) : (
                <input
                  aria-label={`Condition ${i + 1} value`}
                  value={c.value}
                  onChange={(e) => updateCondition(i, { value: e.target.value })}
                  placeholder={c.op === "in" ? "e.g. paid, settled" : "Value"}
                  className={inputCls}
                />
              )}
              <button
                type="button"
                className={btn.ghost}
                aria-label={`Remove condition ${i + 1}`}
                onClick={() => setConditions((prev) => prev.filter((_, j) => j !== i))}
              >
                Remove
              </button>
            </div>
          ))}
        </fieldset>
      )}

      {error && (
        <p role="alert" className="text-xs text-err">
          {error}
        </p>
      )}
      <div className="flex flex-wrap items-center gap-2">
        {conditions.length < MAX_CONDITIONS && (
          <button
            type="button"
            className={btn.ghost}
            onClick={() => setConditions((prev) => [...prev, { field_id: "", op: "eq", value: "" }])}
          >
            + Add a condition
          </button>
        )}
        <button type="button" className={cx(btn.secondary, "ml-auto")} onClick={add}>
          Add to draft
        </button>
      </div>
    </section>
  );
}
