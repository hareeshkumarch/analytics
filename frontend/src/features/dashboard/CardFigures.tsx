"use client";

import React, { useContext } from "react";
import type { CardFigureOut, CardResultOut, CardTableOut } from "@/lib/api/types";
import { HScroll } from "@/components/HScroll";
import { EvidenceContext } from "@/components/SafeMarkdown";
import { Details, cx, figureCls, tableHeadCls, textBtnCls } from "@/components/ui";
import { describeColumns } from "@/features/ask/EvidencePanel";
import { currentPeriod, figureLabel, headlineLabel } from "@/features/dashboard/cards";

export type OpenFigure = (evidenceId: string, quote: string) => void;

/** A figure that opens the query and rows behind it. */
export function FigureButton({
  figure,
  label,
  className,
  onOpen,
}: {
  figure: Pick<CardFigureOut, "text" | "evidence_id">;
  label: string;
  className?: string;
  onOpen: OpenFigure;
}) {
  if (!figure.evidence_id) return <span className={className}>{figure.text}</span>;
  const evidenceId = figure.evidence_id;
  return (
    <button
      type="button"
      onClick={() => onOpen(evidenceId, `${label}: ${figure.text}`)}
      aria-label={`${figure.text}, ${label}: show the query and rows behind this figure`}
      title="Show the query and rows behind this figure"
      className={cx(
        "relative rounded-sm text-left decoration-border-strong decoration-1 underline-offset-4 after:absolute after:-inset-x-1 after:-inset-y-2 after:content-[''] hover:underline",
        className,
      )}
    >
      {figure.text}
    </button>
  );
}

/** What a card shows after its saved queries ran again: its figures now, what they measure and the dates they cover. */
export function RerunFigures({
  result,
  alert,
  comparison,
  onOpen,
}: {
  result: CardResultOut;
  alert: React.ReactNode;
  comparison: React.ReactNode;
  onOpen: OpenFigure;
}) {
  const { headline } = result;
  const figures = result.figures.filter((figure) => !figure.in_kpi);
  const label = headline ? headlineLabel(headline, result) : currentPeriod(result);
  if (!label && !alert && !comparison && figures.length === 0) return null;
  return (
    <div className="space-y-3">
      <div className="space-y-1">
        {headline && (
          <p>
            <FigureButton figure={headline} label={label} className={figureCls} onOpen={onOpen} />
          </p>
        )}
        {alert}
        {comparison ?? (label && <p className="text-base leading-relaxed text-body">{label}</p>)}
      </div>
      {figures.length > 0 && (
        <dl className="divide-y divide-border border-y border-border text-sm">
          {figures.map((figure, i) => (
            <div key={i} className="flex items-baseline justify-between gap-3 py-1.5">
              <dt className="min-w-0 text-secondary">{figureLabel(figure)}</dt>
              <dd className="shrink-0 font-medium tabular-nums text-ink">
                <FigureButton figure={figure} label={figureLabel(figure)} onOpen={onOpen} />
              </dd>
            </div>
          ))}
        </dl>
      )}
    </div>
  );
}

/** What to know about a re-run card's figures, and the older text folded away with its date so it isn't read as current. */
export function RerunNotes({ notes, writtenAt, writtenText }: { notes: string[]; writtenAt: string | null; writtenText: string }) {
  if (notes.length === 0 && !writtenText) return null;
  const writtenOn = writtenAt ? new Date(writtenAt).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : null;
  return (
    <div className="space-y-2">
      {notes.map((note) => (
        <p key={note} className="text-xs leading-relaxed text-secondary">
          {note}
        </p>
      ))}
      {writtenText && (
        <Details className="-mx-1" summary={writtenOn ? `What the answer said on ${writtenOn}` : "What the answer said"}>
          <p className="ml-1 border-l-2 border-border-strong pl-3 text-sm leading-relaxed text-secondary">{writtenText}</p>
        </Details>
      )}
    </div>
  );
}

/** The rows a card is about when they aren't a chart: the first few of each table, with the query behind them. */
export function CardTables({ tables, contextTitle, fill }: { tables: CardTableOut[]; contextTitle: string; fill: boolean }) {
  const openEvidence = useContext(EvidenceContext);
  if (tables.length === 0) return null;
  const stretch = fill && tables.length === 1;
  return (
    <div className={stretch ? "flex flex-1 flex-col" : "space-y-4"}>
      {tables.map((table) => {
        const columns = describeColumns(table);
        const titled = table.title.trim().toLowerCase() !== contextTitle.trim().toLowerCase();
        return (
          <figure key={table.evidence_id} className={stretch ? "flex flex-1 flex-col" : undefined}>
            {titled && <figcaption className="mb-2 text-sm font-medium text-ink">{table.title}</figcaption>}
            <HScroll
              bar
              className={cx("rounded-lg border border-border", stretch && "min-h-32 flex-1")}
              scrollClassName={stretch ? "absolute inset-0" : "relative max-h-80"}
              label={table.title}
            >
              <table className="w-full border-collapse text-left text-sm tabular-nums">
                <thead>
                  <tr className={tableHeadCls}>
                    {columns.map((column, c) => (
                      <th key={c} scope="col" className={cx("sticky top-0 whitespace-nowrap bg-panel px-3 py-2 font-medium", column.numeric && "text-right")}>
                        {column.title}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {table.rows.map((row, r) => (
                    <tr key={r} className="border-t border-border">
                      {columns.map((column, c) => (
                        <td key={c} className={cx("whitespace-nowrap px-3 py-1.5 text-body", column.numeric && "text-right")}>
                          {column.format(row[c])}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </HScroll>
            <p className="mt-2 flex flex-wrap items-center gap-x-3 text-xs text-secondary">
              {table.row_count > table.rows.length && (
                <span>
                  First {table.rows.length} of {table.row_count.toLocaleString()} rows
                </span>
              )}
              {openEvidence && (
                <button type="button" className={textBtnCls} onClick={() => openEvidence(table.evidence_id)}>
                  View source query
                </button>
              )}
            </p>
          </figure>
        );
      })}
    </div>
  );
}
