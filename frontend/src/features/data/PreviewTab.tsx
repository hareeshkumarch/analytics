"use client";

import React, { useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { EmptyState, Notice, Skeleton, btn, coarseTallCls, cx, dialogCls, overlayCls } from "@/components/ui";
import { errorHint, errorMessage } from "@/lib/api/client";
import { useReturnFocus } from "@/lib/focus";
import { useSnapshotPreview } from "@/lib/api/snapshots";
import { toast } from "@/lib/toast";
import type { SnapshotSummary } from "@/lib/workspace";
import { DataTable, cellCls, rowCls } from "@/features/data/DataTable";
import { columnTitle } from "@/lib/chart";

/** Rows that Page Up and Page Down move by in the preview grid. */
const PAGE_ROWS = 10;

interface InspectedCell {
  column: string;
  rowIndex: number;
  text: string;
  formatted: string;
}

function formatCellValue(value: unknown): { text: string; formatted: string } {
  if (typeof value === "object") {
    return { text: JSON.stringify(value), formatted: JSON.stringify(value, null, 2) };
  }
  const str = String(value);
  const trimmed = str.trim();
  if ((trimmed.startsWith("{") && trimmed.endsWith("}")) || (trimmed.startsWith("[") && trimmed.endsWith("]"))) {
    try {
      return { text: str, formatted: JSON.stringify(JSON.parse(trimmed), null, 2) };
    } catch {}
  }
  return { text: str, formatted: str };
}

/**
 * One cell of the preview. Only one cell in the table is in the Tab order at a time (`tabbable`); the arrow keys move
 * between cells (see `PreviewTab`), so a 100-row preview is one Tab stop instead of a thousand. The button fills the
 * whole cell, so a tap anywhere in it opens the value.
 */
function Cell({
  value,
  column,
  row,
  col,
  tabbable,
  onFocusCell,
  onMove,
  onInspect,
  numeric,
}: {
  value: unknown;
  column: string;
  row: number;
  col: number;
  /** A column of numbers: right-aligned, so the digits line up. */
  numeric: boolean;
  tabbable: boolean;
  onFocusCell: (row: number, col: number) => void;
  onMove: (e: React.KeyboardEvent<HTMLButtonElement>, row: number, col: number) => void;
  onInspect: (cell: InspectedCell) => void;
}) {
  const empty = value === null || value === undefined;
  const { text, formatted } = empty ? { text: "null", formatted: "null" } : formatCellValue(value);
  const truncated = text.length > 32 || text.includes("\n");
  return (
    <td className="max-w-[280px] p-0">
      <button
        type="button"
        data-cell={`${row}:${col}`}
        tabIndex={tabbable ? 0 : -1}
        aria-disabled={empty || undefined}
        aria-label={empty ? "Empty" : undefined}
        onFocus={() => onFocusCell(row, col)}
        onKeyDown={(e) => onMove(e, row, col)}
        onClick={empty ? undefined : () => onInspect({ column, rowIndex: row, text, formatted })}
        title={truncated ? "Select to see the full value" : undefined}
        className={cx(
          cellCls,
          coarseTallCls,
          "block w-full truncate whitespace-nowrap focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-focus",
          numeric ? "text-right tabular-nums" : "text-left",
          empty ? "cursor-default italic text-secondary" : "hover:underline",
        )}
      >
        {text}
      </button>
    </td>
  );
}

export function PreviewTab({ snapshot, table }: { snapshot: SnapshotSummary; table: string }) {
  const preview = useSnapshotPreview(snapshot.snapshot_id, table);
  const total = snapshot.table_details?.find((t) => t.name === table)?.row_count;
  const [inspected, setInspected] = useState<InspectedCell | null>(null);
  const returnFocus = useReturnFocus(Boolean(inspected));
  const [current, setCurrent] = useState({ table, row: 0, col: 0 });

  if (preview.isLoading) return <Skeleton className="h-56" />;
  if (preview.error || !preview.data) {
    return (
      <Notice
        tone="err"
        title="Couldn't load a preview"
        action={
          <button type="button" className={btn.secondary} onClick={() => void preview.refetch()}>
            Try again
          </button>
        }
      >
        {errorMessage(preview.error, "No preview is available.")} {errorHint(preview.error)}
      </Notice>
    );
  }

  const { columns, rows, row_count } = preview.data;
  const numericColumns = new Set(columns.filter((c) => rows.some((r) => typeof r[c] === "number") && rows.every((r) => r[c] === null || r[c] === undefined || typeof r[c] === "number")));
  if (!rows.length) return <EmptyState title="This table has no rows" body="The import succeeded, but the source table was empty." />;
  // The cell in the Tab order: the last one focused, back to the first when another table is shown or rows shrink.
  const at = current.table === table ? current : { table, row: 0, col: 0 };
  const activeRow = Math.min(at.row, rows.length - 1);
  const activeCol = Math.min(at.col, columns.length - 1);

  function moveFocus(e: React.KeyboardEvent<HTMLButtonElement>, row: number, col: number) {
    const lastRow = rows.length - 1;
    const lastCol = columns.length - 1;
    const next: Record<string, [number, number]> = {
      ArrowUp: [row - 1, col],
      ArrowDown: [row + 1, col],
      ArrowLeft: [row, col - 1],
      ArrowRight: [row, col + 1],
      PageUp: [row - PAGE_ROWS, col],
      PageDown: [row + PAGE_ROWS, col],
      Home: e.ctrlKey ? [0, 0] : [row, 0],
      End: e.ctrlKey ? [lastRow, lastCol] : [row, lastCol],
    };
    const target = next[e.key];
    if (!target) return;
    e.preventDefault();
    const r = Math.max(0, Math.min(lastRow, target[0]));
    const c = Math.max(0, Math.min(lastCol, target[1]));
    const cell = e.currentTarget.closest("table")?.querySelector<HTMLElement>(`[data-cell="${r}:${c}"]`);
    if (!cell) return;
    cell.focus({ preventScroll: true });
    // Scrolled by the whole cell, and with the scroll region's top padding, so the sticky header row never covers it.
    cell.closest("td")?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }

  return (
    <div className="space-y-3">
      <p className="max-w-prose text-sm text-body">
        {total != null && total > row_count ? `First ${row_count.toLocaleString()} of ${total.toLocaleString()} rows` : `All ${row_count.toLocaleString()} rows`} ·
        select any cell to see its full value
        {/* Arrow keys are for keyboards; a touch screen just taps. */}
        <span className="[@media(pointer:coarse)]:hidden">; the arrow keys move between cells</span>
      </p>
      <DataTable label={`Preview of ${table}`} head={columns} rawHead scrollY minWidth="min-w-max">
        {rows.map((row, i) => (
          <tr key={i} className={rowCls}>
            {columns.map((c, j) => (
              <Cell
                key={c}
                column={c}
                row={i}
                col={j}
                value={row[c]}
                tabbable={i === activeRow && j === activeCol}
                onFocusCell={(r, col) => setCurrent({ table, row: r, col })}
                onMove={moveFocus}
                onInspect={setInspected}
                numeric={numericColumns.has(c)}
              />
            ))}
          </tr>
        ))}
      </DataTable>

      <Dialog.Root open={Boolean(inspected)} onOpenChange={(open) => !open && setInspected(null)}>
        <Dialog.Portal>
          <Dialog.Overlay className={overlayCls} />
          <Dialog.Content
            onCloseAutoFocus={returnFocus}
            className={cx(
              "fixed left-1/2 top-1/2 z-50 w-[min(92vw,560px)] -translate-x-1/2 -translate-y-1/2 p-5 focus:outline-none data-[state=closed]:animate-dialog-out data-[state=open]:animate-dialog-in",
              dialogCls,
            )}
          >
            <Dialog.Title className="text-lg font-semibold text-ink">{inspected ? columnTitle(inspected.column) : ""}</Dialog.Title>
            <Dialog.Description className="mt-0.5 text-sm text-secondary">
              Row {inspected ? (inspected.rowIndex + 1).toLocaleString() : 0} of {table} · column <span className="font-mono text-xs">{inspected?.column}</span>
            </Dialog.Description>
            <pre className="mt-3 max-h-[50vh] overflow-auto whitespace-pre-wrap break-words rounded-lg border border-border bg-panel p-3 font-mono text-xs leading-relaxed text-ink">
              {inspected?.formatted}
            </pre>
            <div className="mt-4 flex items-center justify-end gap-2">
              {/* Dismiss on the left, the one real action solid on the right, as in every other dialog. */}
              <Dialog.Close asChild>
                <button type="button" className={btn.secondary}>
                  Close
                </button>
              </Dialog.Close>
              <button
                type="button"
                className={btn.primary}
                onClick={() => {
                  if (!inspected) return;
                  const text = inspected.formatted;
                  // Only say "copied" once the browser has actually written it.
                  if (!navigator.clipboard) return toast("Copying isn't available in this browser. Select the text instead.");
                  navigator.clipboard.writeText(text).then(
                    () => toast("Cell value copied."),
                    () => toast("Couldn't copy. Select the text instead."),
                  );
                }}
              >
                Copy value
              </button>
            </div>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </div>
  );
}
