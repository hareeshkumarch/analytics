import React from "react";
import { HScroll } from "@/components/HScroll";
import { Icon } from "@/components/Icon";
import { RichSelect } from "@/components/RichSelect";
import { btnSm, coarseTallCls, cx, tableHeadCls } from "@/components/styles";

export const rowCls = "border-t border-border align-top";
export const cellCls = "px-3.5 py-2.5";

export type SortDir = "asc" | "desc";

/** A column header: plain text, or an object when it is right-aligned, hidden, or sortable. */
export type HeadCell =
  | string
  | {
      label: string;
      align?: "right";
      srOnly?: boolean;
      className?: string;
      /** `dir` is null when another column is the active sort. */
      sort?: { dir: SortDir | null; onToggle: () => void };
    };

export function DataTable({
  label,
  head,
  minWidth = "min-w-[560px]",
  rawHead = false,
  scrollY = false,
  stack = false,
  children,
}: {
  label: string;
  head: HeadCell[];
  minWidth?: string;
  rawHead?: boolean;
  scrollY?: boolean;
  /**
   * When the table's box is narrower than 560px (a phone, or a narrow card), show each row as a block instead of a wide
   * row (`.table-stack` in globals.css): the cell marked
   * `data-stack-lead` on its own line, then every cell with a `data-label` under that column name, two to a line
   * (`data-stack-wide` for a long one that takes the whole line; `data-stack-hide` to leave a cell out). Give such a table a
   * `minWidth` that starts at `sm:`, so nothing is pushed off-screen on a phone. The column headers are hidden there, so
   * sortable columns are offered as a "Sort by" select and a direction button above the blocks.
   */
  stack?: boolean;
  children: React.ReactNode;
}) {
  const table = (
    <table className={cx("w-full border-collapse text-left text-sm", minWidth, stack && "table-stack")}>
      <caption className="sr-only">{label}</caption>
      <thead className={scrollY ? "sticky top-0 z-10" : undefined}>
        <tr className={rawHead ? "bg-panel font-mono text-xs text-secondary" : tableHeadCls}>
          {head.map((h) => {
            const cell = typeof h === "string" ? { label: h } : h;
            const right = cell.align === "right";
            return (
              <th
                key={cell.label}
                scope="col"
                aria-sort={cell.sort ? (cell.sort.dir === "asc" ? "ascending" : cell.sort.dir === "desc" ? "descending" : "none") : undefined}
                className={cx("whitespace-nowrap px-3.5", cell.sort ? "py-1.5" : "py-2.5", "font-medium", right && "text-right", cell.className)}
              >
                {cell.srOnly ? (
                  <span className="sr-only">{cell.label}</span>
                ) : cell.sort ? (
                  <button
                    type="button"
                    onClick={cell.sort.onToggle}
                    className={cx(
                      "-mx-2 inline-flex min-h-[28px] items-center gap-1 rounded-md px-2 font-medium transition-colors hover:text-ink",
                      coarseTallCls,
                      cell.sort.dir && "text-ink"
                    )}
                  >
                    {cell.label}
                    <Icon
                      name={cell.sort.dir === "asc" ? "arrow-up" : "arrow-down"}
                      className={cx("h-3 w-3", !cell.sort.dir && "opacity-30")}
                      strokeWidth={2.25}
                    />
                  </button>
                ) : (
                  cell.label
                )}
              </th>
            );
          })}
        </tr>
      </thead>
      <tbody>{children}</tbody>
    </table>
  );
  const framed = scrollY ? (
    <div
      role="region"
      aria-label={label}
      className="scroll-fade-x max-h-[480px] scroll-pt-11 overflow-auto overscroll-contain rounded-lg border border-border"
    >
      {table}
    </div>
  ) : (
    <HScroll bar className="rounded-lg border border-border" label={label}>
      {table}
    </HScroll>
  );
  const sorts = stack ? head.flatMap((h) => (typeof h !== "string" && h.sort ? [{ label: h.label, ...h.sort }] : [])) : [];
  if (!stack) return framed;
  const active = sorts.find((s) => s.dir !== null);
  return (
    // The wrapper is what the stacking measures (an inline-size container), so a narrow card stacks as a phone does.
    <div className="[container-type:inline-size]">
      {sorts.length > 0 && (
        <div className="table-stack-sort mb-2 items-center gap-2">
          <span className="text-xs text-secondary">Sort by</span>
          <RichSelect
            dense
            ariaLabel={`Sort ${label.toLowerCase()} by`}
            value={active?.label ?? ""}
            placeholder="Choose a column"
            options={sorts.map((s) => ({ value: s.label, label: s.label }))}
            onChange={(v) => sorts.find((s) => s.label === v && s.dir === null)?.onToggle()}
          />
          {active && (
            <button
              type="button"
              onClick={active.onToggle}
              aria-label={active.dir === "asc" ? "Ascending; switch to descending" : "Descending; switch to ascending"}
              className={btnSm.icon}
            >
              <Icon name={active.dir === "asc" ? "arrow-up" : "arrow-down"} className="h-3.5 w-3.5" strokeWidth={2.25} />
            </button>
          )}
        </div>
      )}
      {framed}
    </div>
  );
}
