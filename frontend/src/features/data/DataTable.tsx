import React from "react";
import { HScroll } from "@/components/HScroll";
import { Icon } from "@/components/Icon";
import { RichSelect } from "@/components/RichSelect";
import { btnSm, coarseTallCls, cx, tableHeadCls } from "@/components/styles";

export const rowCls = "border-t border-border align-top";
export const cellCls = "px-3.5 py-2.5";

export type SortDir = "asc" | "desc";

export type HeadCell =
  | string
  | {
      label: string;
      align?: "right";
      srOnly?: boolean;
      className?: string;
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
