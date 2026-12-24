"use client";

import React, { useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { useQuery } from "@tanstack/react-query";
import { apiFetch } from "@/lib/api/client";
import { HScroll } from "@/components/HScroll";
import { Details, Notice, Skeleton, btn, btnSm, eyebrowCls, overlayCls, tableHeadCls, textBtnCls } from "@/components/ui";
import { OPERATION_LABELS } from "@/features/ask/askTypes";
import { columnCurrency, columnTitle, dateFormats, dateUnit } from "@/lib/chart";
import { capitalized, isNumberText, isWholeNumberText } from "@/lib/scan";
import { useReturnFocus } from "@/lib/focus";
import { relativeTime, workspacePath } from "@/lib/workspace";
import { zoneName } from "@/lib/workspaceSettings";
import { moneyLocale } from "@/lib/money";

export interface EvidenceRecord {
  evidence_id: string;
  task_id?: string;
  operation: string;
  purpose: string;
  sql: string;
  row_count: number;
  truncated: boolean;
  snapshot_id: string;
  execution_ms?: number;
  semantic_version_id?: string | null;
  metric_ids?: string[];
  business_timezone?: string;
  query_ir_hash: string;
  result_hash: string;
  columns: string[];
  rows: unknown[][];
  currencies?: Record<string, string>;
  additive_columns?: string[];
  percent_columns?: string[];
  method?: string;
  cautions?: string[];
  inputs?: { evidence_id: string; row: number; column: string; value: string }[];
  read_at?: string;
  live_reads?: string[];
  constants?: { position: number; value: string; label: string }[];
}

function asNumber(value: unknown): number | null {
  if (typeof value === "number") return value;
  if (typeof value !== "string" || !isNumberText(value)) return null;
  const number = Number(value);
  return isWholeNumberText(value) && !Number.isSafeInteger(number) ? null : number;
}

function formatInput(value: string): string {
  return asNumber(value)?.toLocaleString(undefined, { maximumFractionDigits: 4 }) ?? value;
}

const percentFormat = new Intl.NumberFormat(undefined, { style: "percent", maximumFractionDigits: 1 });

const SUMMED_OPERATIONS = new Set(["aggregate", "contribution_breakdown", "trend", "detail"]);

interface Column {
  title: string;
  numeric: boolean;
  format: (value: unknown) => string;
  summable: boolean;
}

export function describeColumns(ev: Pick<EvidenceRecord, "columns" | "rows" | "currencies" | "additive_columns" | "percent_columns">): Column[] {
  const additive = new Set(ev.additive_columns ?? []);
  const percent = new Set(ev.percent_columns ?? []);
  return ev.columns.map((name, c) => {
    const values = ev.rows.map((row) => row[c]).filter((v) => v !== null && v !== undefined);
    const numbers = values.map(asNumber);
    const numeric = values.length > 0 && numbers.every((n) => n !== null);
    const currency = numeric ? ev.currencies?.[name] ?? columnCurrency(name) : null;
    const whole = numbers.every((n) => n === null || Number.isInteger(n));
    const money = currency
      ? new Intl.NumberFormat(moneyLocale(currency), { style: "currency", currency, ...(whole ? { maximumFractionDigits: 0 } : {}) })
      : null;
    const unit = numeric ? null : dateUnit(values.map(String));
    const dates = unit ? dateFormats(unit, values.map(String)) : null;
    const format = (value: unknown) => {
      if (value === null || value === undefined) return "—";
      const number = numeric ? asNumber(value) : null;
      if (typeof value === "boolean") return value ? "Yes" : "No";
      if (number !== null && percent.has(name)) return percentFormat.format(number);
      if (number !== null) return money ? money.format(number) : number.toLocaleString(undefined, { maximumFractionDigits: 4 });
      return dates ? dates.medium(String(value)) : String(value);
    };
    return { title: columnTitle(name, currency), numeric, format, summable: Boolean(currency) && additive.has(name) };
  });
}

export function EvidencePanel({
  workspaceId,
  source,
  evidenceId,
  quote,
  onOpen,
  onClose,
}: {
  workspaceId: string;
  source: string;
  evidenceId: string;
  quote?: string | null;
  onOpen: (evidenceId: string) => void;
  onClose: () => void;
}) {
  const query = useQuery({
    queryKey: ["evidence", workspaceId, source, evidenceId],
    queryFn: () => apiFetch<EvidenceRecord>(workspacePath(workspaceId, `${source}/evidence/${encodeURIComponent(evidenceId)}`)),
    staleTime: Infinity,
    retry: false,
  });

  const [copiedSql, setCopiedSql] = useState(false);
  const returnFocus = useReturnFocus(true);
  const ev = query.data;
  const shown = ev?.rows?.length ?? 0;
  const columns = ev ? describeColumns(ev) : [];
  const totals =
    ev && SUMMED_OPERATIONS.has(ev.operation) && shown > 1 && shown === ev.row_count && !columns[0]?.numeric && columns.some((c) => c.summable)
      ? columns.map((c, i) => (c.summable ? c.format(ev.rows.reduce((sum, row) => sum + (Number(row[i]) || 0), 0)) : null))
      : null;

  async function copySql() {
    if (!ev?.sql) return;
    try {
      await navigator.clipboard.writeText(ev.sql);
      setCopiedSql(true);
      window.setTimeout(() => setCopiedSql(false), 1500);
    } catch {
      setCopiedSql(false);
    }
  }

  return (
    <Dialog.Root open onOpenChange={(open) => !open && onClose()}>
      <Dialog.Portal>
        <Dialog.Overlay className={overlayCls} />
        <Dialog.Content
          aria-describedby={undefined}
          onCloseAutoFocus={returnFocus}
          className="fixed inset-y-0 right-0 z-50 flex w-full max-w-[640px] flex-col border-l border-ink/20 bg-surface shadow-pop focus:outline-none data-[state=closed]:animate-drawer-out data-[state=open]:animate-drawer-in"
        >
          <header className="flex items-start justify-between gap-3 border-b border-border px-5 py-4">
            <div className="min-w-0">
              <p className={eyebrowCls}>{quote ? "Evidence for" : "Evidence"}</p>
              {quote && <blockquote className="mt-1.5 border-l-2 border-border-strong pl-3 text-md leading-snug text-ink">{quote}</blockquote>}
              <Dialog.Title className={quote ? "mt-3 text-base font-semibold text-ink" : "mt-1 text-lg font-semibold text-ink"}>
                {ev?.purpose || "Query behind this figure"}
              </Dialog.Title>
              {ev && (
                <p className="mt-0.5 text-sm text-secondary">
                  {(ev.row_count ?? 0).toLocaleString()} row{ev.row_count === 1 ? "" : "s"}
                  {shown < ev.row_count ? `, first ${shown} shown` : ""}
                  {ev.truncated ? ", limited by the row cap" : ""}
                  {ev.read_at && (
                    <span title={new Date(ev.read_at).toLocaleString()}> · read live {relativeTime(ev.read_at)}</span>
                  )}
                </p>
              )}
            </div>
            <Dialog.Close className={btn.secondary}>Close</Dialog.Close>
          </header>

          <div className="flex-1 space-y-5 overflow-y-auto px-5 py-4">
            {query.isLoading && <Skeleton className="h-32" />}
            {query.isError && (
              <Notice
                tone="err"
                title="This evidence isn't available"
                action={
                  <button type="button" className={btn.secondary} onClick={() => void query.refetch()}>
                    Try again
                  </button>
                }
              >
                It couldn&apos;t be loaded. The run may have been deleted or the API may be unreachable; try again, or re-run the question.
              </Notice>
            )}
            {ev && (
              <>
                <section aria-label="The rows behind this figure">
                  {shown === 0 ? (
                    <p className="text-sm text-secondary">The query returned no rows.</p>
                  ) : (
                    <HScroll bar className="rounded-lg border border-border" label="Evidence rows">
                      <table className="w-full border-collapse text-left text-sm tabular-nums">
                        <thead>
                          <tr className={tableHeadCls}>
                            {columns.map((col, c) => (
                              <th key={c} scope="col" className={`whitespace-nowrap px-3 py-2 font-medium ${col.numeric ? "text-right" : ""}`}>
                                {col.title}
                              </th>
                            ))}
                          </tr>
                        </thead>
                        <tbody>
                          {ev.rows.map((row, r) => (
                            <tr key={r} className="border-t border-border">
                              {columns.map((col, c) => (
                                <td key={c} className={`whitespace-nowrap px-3 py-2 text-body ${col.numeric ? "text-right" : ""}`}>
                                  {col.format(row[c])}
                                </td>
                              ))}
                            </tr>
                          ))}
                        </tbody>
                        {totals && (
                          <tfoot>
                            <tr className="border-t border-border-strong font-medium text-ink">
                              {totals.map((total, c) => (
                                <td key={c} className={`whitespace-nowrap px-3 py-2 ${columns[c].numeric ? "text-right" : ""}`}>
                                  {c === 0 ? "Total" : total}
                                </td>
                              ))}
                            </tr>
                          </tfoot>
                        )}
                      </table>
                    </HScroll>
                  )}
                </section>

                {ev.method && (
                  <section aria-label="What to keep in mind">
                    <h3 className={eyebrowCls}>What to keep in mind</h3>
                    <ul className="mt-2 space-y-1.5 text-sm text-body">
                      {[...(ev.cautions ?? []), ev.method].map((note) => (
                        <li key={note}>{note}</li>
                      ))}
                    </ul>
                  </section>
                )}

                {ev.inputs && ev.inputs.length > 0 && (
                  <section aria-label="What it was worked out from">
                    <h3 className={eyebrowCls}>Worked out from</h3>
                    <ul className="mt-2 divide-y divide-border rounded-lg border border-border text-sm">
                      {ev.inputs.map((input, i) => (
                        <li key={i} className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 px-3 py-2">
                          <span className="text-body">
                            {columnTitle(input.column)} <span className="tabular-nums text-ink">{formatInput(input.value)}</span>
                          </span>
                          <button type="button" className={textBtnCls} onClick={() => onOpen(input.evidence_id)}>
                            Show its query and rows
                          </button>
                        </li>
                      ))}
                      {ev.constants?.map((constant) => (
                        <li key={`c${constant.position}`} className="px-3 py-2 text-body">
                          {capitalized(constant.label)} <span className="tabular-nums text-ink">{formatInput(constant.value)}</span>
                        </li>
                      ))}
                    </ul>
                  </section>
                )}

                <Details summary={ev.inputs ? "How it was calculated (formula)" : "How it was calculated (SQL)"}>
                  <div className="space-y-2">
                    <div className="flex justify-end">
                      <button type="button" onClick={() => void copySql()} className={btnSm.secondary}>
                        {copiedSql ? "Copied" : ev.inputs ? "Copy formula" : "Copy SQL"}
                      </button>
                    </div>
                    <HScroll bar fadeFrom="from-panel" className="rounded-lg border border-border bg-panel" label="SQL query">
                      <pre className="px-3.5 py-3 font-mono text-xs leading-relaxed text-ink">
                        <code>{ev.sql}</code>
                      </pre>
                    </HScroll>
                  </div>
                </Details>

                {ev.live_reads && ev.live_reads.length > 0 && (
                  <Details summary="What was read from your database (SQL)">
                    <HScroll bar fadeFrom="from-panel" className="rounded-lg border border-border bg-panel" label="Statements run in your database">
                      <pre className="px-3.5 py-3 font-mono text-xs leading-relaxed text-ink">
                        <code>{ev.live_reads.join("\n\n")}</code>
                      </pre>
                    </HScroll>
                  </Details>
                )}

                <Details summary="Technical identifiers">
                  <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-xs">
                    <dt className="text-secondary">Operation</dt>
                    <dd className="text-body">{OPERATION_LABELS[ev.operation ?? ""] ?? (ev.operation ?? "Query").replaceAll("_", " ")}</dd>
                    {ev.execution_ms !== undefined && (
                      <>
                        <dt className="text-secondary">Took</dt>
                        <dd className="text-body">{ev.execution_ms.toLocaleString()} ms</dd>
                      </>
                    )}
                    <dt className="text-secondary">Evidence</dt>
                    <dd className="break-all font-mono text-body">{evidenceId}</dd>
                    <dt className="text-secondary">Snapshot</dt>
                    <dd className="break-all font-mono text-body">{ev.snapshot_id}</dd>
                    {ev.semantic_version_id && (
                      <>
                        <dt className="text-secondary">Definitions</dt>
                        <dd className="break-all font-mono text-body">{ev.semantic_version_id}</dd>
                      </>
                    )}
                    {ev.metric_ids && ev.metric_ids.length > 0 && (
                      <>
                        <dt className="text-secondary">Metrics</dt>
                        <dd className="break-all font-mono text-body">{ev.metric_ids.join(", ")}</dd>
                      </>
                    )}
                    {ev.business_timezone && (
                      <>
                        <dt className="text-secondary">Time zone</dt>
                        <dd className="text-body">{zoneName(ev.business_timezone).label}</dd>
                      </>
                    )}
                    {ev.task_id && (
                      <>
                        <dt className="text-secondary">Step</dt>
                        <dd className="break-all font-mono text-body">{ev.task_id}</dd>
                      </>
                    )}
                    <dt className="text-secondary">Query hash</dt>
                    <dd className="break-all font-mono text-body">{ev.query_ir_hash}</dd>
                    <dt className="text-secondary">Result hash</dt>
                    <dd className="break-all font-mono text-body">{ev.result_hash}</dd>
                  </dl>
                </Details>
              </>
            )}
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
