"use client";

import React, { createContext, memo, useContext, useMemo, useState } from "react";
import { HScroll } from "@/components/HScroll";
import { textBtnCls } from "@/components/ui";
import { citationNumbers, parseEvidenceCitation, splitLeadSentence } from "@/lib/text";

const SAFE_PROTOCOLS = new Set(["http:", "https:", "mailto:"]);

function safeHref(href: string): string | null {
  try {
    const url = new URL(href);
    return SAFE_PROTOCOLS.has(url.protocol) ? url.toString() : null;
  } catch {
    return null;
  }
}

export const EvidenceContext = createContext<((evidenceId: string) => void) | null>(null);
const CitationNumbers = createContext<Map<string, number>>(new Map());

function EvidenceChip({ id, suffix }: { id: string; suffix?: string }) {
  const open = useContext(EvidenceContext);
  const number = useContext(CitationNumbers).get(id) ?? 0;
  const label = number ? String(number) : "•";
  // Fixed 12px text rather than a <sup> scaled by em: a superscript of a scaled font came out near 7.5px. The
  // chip is 18px tall so it doesn't stretch the line, and the ::after layer widens the tap area to 24px.
  if (!open) {
    return (
      <span className="ml-0.5 align-[0.15em] text-xs font-medium text-secondary">
        {label}
        {suffix}
      </span>
    );
  }
  return (
    <button
      type="button"
      onClick={() => open(id)}
      aria-label={`Source ${label}: show the query and rows behind this figure`}
      title="Show the query and rows behind this figure"
      // The hairline ring gives the chip an edge at rest: its soft fill alone is nearly the page colour in light theme.
      className="relative ml-1 inline-flex h-[18px] min-w-[20px] items-center justify-center rounded-sm bg-accent-soft px-1 align-[0.15em] text-xs font-semibold leading-none text-accent transition-colors after:absolute after:-inset-[3px] after:content-[''] hover:bg-ink/[0.12] dark:hover:bg-ink/20"
    >
      {label}
    </button>
  );
}

const MAX_INLINE_DEPTH = 6;

const isSpace = (ch: string | undefined): boolean => ch === " " || ch === "\t" || ch === "\n" || ch === "\r";
const isWordChar = (ch: string | undefined): boolean => ch !== undefined && /\w/.test(ch);

function findClosingDelimiter(
  text: string,
  from: number,
  marker: string,
  requireBoundary: boolean,
): { index: number; lineExhausted: boolean } {
  const len = marker.length;
  const lineEnd = text.indexOf("\n", from);
  const limit = lineEnd === -1 ? text.length : lineEnd;
  for (let idx = text.indexOf(marker, from); idx !== -1 && idx <= limit - len; idx = text.indexOf(marker, idx + 1)) {
    if (idx === from) continue;
    if (isSpace(text[idx - 1])) continue;
    if (len === 1 && (text[idx - 1] === marker || text[idx + 1] === marker)) continue;
    if (requireBoundary && isWordChar(text[idx + len])) continue;
    return { index: idx, lineExhausted: false };
  }
  return { index: -1, lineExhausted: lineEnd === -1 };
}

function stripTrailingHeadingHashes(text: string): string {
  let end = text.length;
  while (end > 0 && text[end - 1] === "#") end--;
  if (end === text.length || end === 0 || !isSpace(text[end - 1])) return text;
  while (end > 0 && isSpace(text[end - 1])) end--;
  return text.slice(0, end);
}

function renderInline(text: string, keyPrefix: string, depth = 0): React.ReactNode[] {
  if (!text || depth >= MAX_INLINE_DEPTH) return text ? [text] : [];
  const out: React.ReactNode[] = [];
  let plainStart = 0;
  let pos = 0;
  let seq = 0;
  let nextCloseBracket = -2;
  const noMore = { code: false, dstar: false, star: false, dunder: false, under: false };

  const flushPlain = (end: number) => {
    if (end > plainStart) out.push(text.slice(plainStart, end));
  };

  while (pos < text.length) {
    const ch = text[pos];

    if (ch === "`" && !noMore.code) {
      const close = text.indexOf("`", pos + 1);
      if (close === -1 || text.slice(pos + 1, close).includes("\n")) {
        if (close === -1) noMore.code = true;
        pos += 1;
        continue;
      }
      if (close > pos + 1) {
        flushPlain(pos);
        out.push(
          <code key={`${keyPrefix}-${seq++}`} className="rounded-sm bg-panel px-1.5 py-0.5 font-mono text-[0.86em] text-ink">
            {text.slice(pos + 1, close)}
          </code>
        );
        pos = close + 1;
        plainStart = pos;
        continue;
      }
      pos += 1;
      continue;
    }

    if (ch === "[") {
      const citation = parseEvidenceCitation(text, pos);
      if (citation) {
        flushPlain(pos);
        const key = `${keyPrefix}-${seq++}`;
        citation.ids.forEach((id, n) =>
          out.push(<EvidenceChip key={`${key}-${n}`} id={id} suffix={n < citation.ids.length - 1 ? "," : undefined} />)
        );
        pos = citation.end;
        plainStart = pos;
        continue;
      }
      if (nextCloseBracket !== -1 && nextCloseBracket <= pos) {
        nextCloseBracket = text.indexOf("]", pos + 1);
      }
      if (
        nextCloseBracket > pos + 1 &&
        text[nextCloseBracket + 1] === "(" &&
        !text.slice(pos + 1, nextCloseBracket).includes("\n")
      ) {
        let k = nextCloseBracket + 2;
        while (k < text.length && text[k] !== ")" && !isSpace(text[k])) k++;
        if (k < text.length && text[k] === ")" && k > nextCloseBracket + 2) {
          flushPlain(pos);
          const label = text.slice(pos + 1, nextCloseBracket);
          const rawHref = text.slice(nextCloseBracket + 2, k);
          const href = safeHref(rawHref);
          const key = `${keyPrefix}-${seq++}`;
          out.push(
            href ? (
              <a
                key={key}
                href={href}
                target="_blank"
                rel="noopener noreferrer nofollow"
                className="font-medium text-accent underline decoration-accent/30 underline-offset-2 hover:decoration-accent"
              >
                {label}
                <span className="ml-1 text-[0.8em] font-normal text-secondary">({new URL(href).host || "email"})</span>
              </a>
            ) : (
              text.slice(pos, k + 1)
            )
          );
          pos = k + 1;
          plainStart = pos;
          continue;
        }
      }
      pos += 1;
      continue;
    }

    if (ch === "*" && text[pos + 1] === "*") {
      if (!noMore.dstar && !isSpace(text[pos + 2])) {
        const close = findClosingDelimiter(text, pos + 2, "**", false);
        if (close.index !== -1) {
          flushPlain(pos);
          const key = `${keyPrefix}-${seq++}`;
          out.push(
            <strong key={key} className="font-semibold text-ink">
              {renderInline(text.slice(pos + 2, close.index), key, depth + 1)}
            </strong>
          );
          pos = close.index + 2;
          plainStart = pos;
          continue;
        }
        if (close.lineExhausted) noMore.dstar = true;
      }
      pos += 2;
      continue;
    }

    if (ch === "*") {
      if (!noMore.star && !isSpace(text[pos + 1])) {
        const close = findClosingDelimiter(text, pos + 1, "*", false);
        if (close.index !== -1) {
          flushPlain(pos);
          const key = `${keyPrefix}-${seq++}`;
          out.push(
            <em key={key} className="italic">
              {renderInline(text.slice(pos + 1, close.index), key, depth + 1)}
            </em>
          );
          pos = close.index + 1;
          plainStart = pos;
          continue;
        }
        if (close.lineExhausted) noMore.star = true;
      }
      pos += 1;
      continue;
    }

    if (ch === "_" && text[pos + 1] === "_") {
      if (!noMore.dunder && !isWordChar(text[pos - 1]) && !isSpace(text[pos + 2])) {
        const close = findClosingDelimiter(text, pos + 2, "__", true);
        if (close.index !== -1) {
          flushPlain(pos);
          const key = `${keyPrefix}-${seq++}`;
          out.push(
            <strong key={key} className="font-semibold text-ink">
              {renderInline(text.slice(pos + 2, close.index), key, depth + 1)}
            </strong>
          );
          pos = close.index + 2;
          plainStart = pos;
          continue;
        }
        if (close.lineExhausted) noMore.dunder = true;
      }
      pos += 2;
      continue;
    }

    if (ch === "_") {
      if (!noMore.under && !isWordChar(text[pos - 1]) && !isSpace(text[pos + 1])) {
        const close = findClosingDelimiter(text, pos + 1, "_", true);
        if (close.index !== -1) {
          flushPlain(pos);
          const key = `${keyPrefix}-${seq++}`;
          out.push(
            <em key={key} className="italic">
              {renderInline(text.slice(pos + 1, close.index), key, depth + 1)}
            </em>
          );
          pos = close.index + 1;
          plainStart = pos;
          continue;
        }
        if (close.lineExhausted) noMore.under = true;
      }
      pos += 1;
      continue;
    }

    pos += 1;
  }

  flushPlain(text.length);
  return out;
}

type Block =
  | { kind: "heading"; level: number; text: string }
  | { kind: "para"; text: string }
  | { kind: "list"; ordered: boolean; start: number; items: { text: string; children: string[] }[] }
  | { kind: "quote"; text: string }
  | { kind: "code"; lang: string; text: string }
  | { kind: "table"; head: string[]; rows: string[][]; align: Align[]; kinds: CellKind[] }
  | { kind: "rule" };

type Align = "left" | "right" | "center" | null;
type CellKind = "figure" | "date" | "text";

const splitRow = (line: string) =>
  line
    .trim()
    .replace(/^\|/, "")
    .replace(/\|$/, "")
    .split("|")
    .map((c) => c.trim());

/** `:---` left, `---:` right, `:---:` centre, `---` unset. */
function alignOf(cell: string): Align {
  const left = cell.startsWith(":");
  const right = cell.endsWith(":");
  return left && right ? "center" : right ? "right" : left ? "left" : null;
}

/** Figures such as "2,900.00", "₹1,220", "-4.5%", "INR 12K" or "(300)": text with citations and emphasis removed. */
const NUMERIC_CELL = /^[-+−]?\(?(?:[\p{Sc}]|[A-Z]{3})?\s?[-+−]?\d[\d,.\s]*\)?\s?(?:%|[kKmMbB]|[\p{Sc}])?$/u;
/** Dates such as "2026-10-01", "2026-10", "2026-10-01 14:00", "1 Oct 2026", "Oct 1, 2026" or "October 2026". */
const DATE_CELL = /^(?:\d{4}-\d{2}(?:-\d{2})?(?:[T ]\d{2}:\d{2}(?::\d{2})?)?|\d{1,2} \p{L}{3,9}\.?,? \d{4}|\p{L}{3,9}\.? \d{1,2},? \d{4}|\p{L}{3,9} \d{4})$/u;
const EMPTY_CELL = /^(?:|—|–|-|n\/a|N\/A)$/;
const plainCell = (cell: string) => cell.replace(/\[ev_[^\]]*\]/g, "").replace(/[*_`]/g, "").trim();

/** A column is a figure or a date column when every filled cell is one; those never wrap. */
function columnKinds(rows: string[][], columns: number): CellKind[] {
  return Array.from({ length: columns }, (_, c) => {
    const filled = rows.map((row) => plainCell(row[c] ?? "")).filter((cell) => !EMPTY_CELL.test(cell));
    if (filled.length === 0) return "text";
    if (filled.every((cell) => NUMERIC_CELL.test(cell))) return "figure";
    return filled.every((cell) => DATE_CELL.test(cell)) ? "date" : "text";
  });
}

/** Columns without an explicit alignment are right-aligned when they hold figures, so digits line up. */
const columnAlign = (explicit: Align[], kinds: CellKind[]): Align[] => kinds.map((kind, c) => explicit[c] ?? (kind === "figure" ? "right" : null));

const ALIGN_CLS: Record<Exclude<Align, null>, string> = { left: "text-left", right: "text-right", center: "text-center" };

function parse(src: string): Block[] {
  const lines = src.replace(/\r\n?/g, "\n").split("\n");
  const blocks: Block[] = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();

    if (!trimmed) {
      i++;
      continue;
    }

    const fence = /^(```|~~~)\s*([\w+-]*)/.exec(trimmed);
    if (fence) {
      const body: string[] = [];
      i++;
      while (i < lines.length && !lines[i].trim().startsWith(fence[1])) body.push(lines[i++]);
      i++;
      blocks.push({ kind: "code", lang: fence[2], text: body.join("\n") });
      continue;
    }

    const heading = /^(#{1,6})\s+(.*)$/.exec(trimmed);
    if (heading) {
      blocks.push({ kind: "heading", level: heading[1].length, text: stripTrailingHeadingHashes(heading[2]) });
      i++;
      continue;
    }

    if (/^(-{3,}|\*{3,}|_{3,})$/.test(trimmed)) {
      blocks.push({ kind: "rule" });
      i++;
      continue;
    }

    if (trimmed.startsWith("|") && i + 1 < lines.length && /^\|?\s*:?-{2,}/.test(lines[i + 1].trim())) {
      const head = splitRow(trimmed);
      const explicit = splitRow(lines[i + 1]).map(alignOf);
      const rows: string[][] = [];
      i += 2;
      while (i < lines.length && lines[i].trim().startsWith("|")) rows.push(splitRow(lines[i++]));
      const kinds = columnKinds(rows, head.length);
      blocks.push({ kind: "table", head, rows, align: columnAlign(explicit, kinds), kinds });
      continue;
    }

    if (trimmed.startsWith(">")) {
      const body: string[] = [];
      while (i < lines.length && lines[i].trim().startsWith(">")) body.push(lines[i++].trim().replace(/^>\s?/, ""));
      blocks.push({ kind: "quote", text: body.join(" ") });
      continue;
    }

    const listItem = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/;
    const first = listItem.exec(line);
    if (first) {
      const ordered = /\d/.test(first[2]);
      const baseIndent = first[1].length;
      const items: { text: string; children: string[] }[] = [];
      while (i < lines.length) {
        const m = listItem.exec(lines[i]);
        if (!m) {
          if (lines[i].trim() && /^\s{2,}/.test(lines[i]) && items.length) {
            items[items.length - 1].text += ` ${lines[i].trim()}`;
            i++;
            continue;
          }
          let next = i;
          while (next < lines.length && !lines[next].trim()) next++;
          const resumed = next > i && next < lines.length ? listItem.exec(lines[next]) : null;
          if (resumed && items.length && (resumed[1].length > baseIndent || /\d/.test(resumed[2]) === ordered)) {
            i = next;
            continue;
          }
          break;
        }
        if (m[1].length > baseIndent && items.length) items[items.length - 1].children.push(m[3]);
        else if (/\d/.test(m[2]) === ordered) items.push({ text: m[3], children: [] });
        else break;
        i++;
      }
      blocks.push({ kind: "list", ordered, start: ordered ? parseInt(first[2], 10) : 1, items });
      continue;
    }

    const para: string[] = [trimmed];
    i++;
    while (
      i < lines.length &&
      lines[i].trim() &&
      !/^(#{1,6}\s|```|~~~|>|\||(-{3,}|\*{3,})$)/.test(lines[i].trim()) &&
      !listItem.test(lines[i])
    ) {
      para.push(lines[i++].trim());
    }
    blocks.push({ kind: "para", text: para.join(" ") });
  }
  return blocks;
}

const TABLE_ROWS = 10;
const CELL_CLS: Record<CellKind, string> = {
  figure: "whitespace-nowrap",
  date: "whitespace-nowrap",
  text: "min-w-[14ch] max-w-[28ch]",
};

/**
 * A table from an answer. Figures and dates never wrap and text columns keep a readable width, so a wide table scrolls
 * sideways instead of squeezing names onto four lines. Up to three columns it is only as wide as its content.
 */
function AnswerTable({ table, keyPrefix }: { table: Extract<Block, { kind: "table" }>; keyPrefix: string }) {
  const [all, setAll] = useState(false);
  const narrow = table.head.length <= 3;
  const long = table.rows.length > TABLE_ROWS + 2;
  const rows = long && !all ? table.rows.slice(0, TABLE_ROWS) : table.rows;
  const alignCls = (c: number) => (table.align[c] ? ALIGN_CLS[table.align[c]] : "");
  return (
    <div>
      <HScroll
        bar
        fadeFrom="from-canvas"
        className={`rounded-lg border border-border ${narrow ? "w-fit min-w-[min(100%,28rem)] max-w-full" : ""}`}
        label={`Table: ${table.head.slice(0, 3).join(", ")}`}
      >
        <table className={`border-collapse text-left text-sm tabular-nums ${narrow ? "w-full" : "w-max min-w-full"}`}>
          <thead>
            <tr className="bg-panel">
              {table.head.map((h, c) => (
                <th key={c} scope="col" className={`whitespace-nowrap px-3.5 py-2.5 text-xs font-medium text-secondary ${alignCls(c)}`}>
                  {renderInline(h, `${keyPrefix}h${c}`)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, r) => (
              <tr key={r} className="border-t border-border">
                {table.head.map((_, c) => (
                  <td key={c} className={`px-3.5 py-2.5 align-top text-body ${CELL_CLS[table.kinds[c]]} ${alignCls(c)}`}>
                    {renderInline(row[c] ?? "", `${keyPrefix}r${r}c${c}`)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </HScroll>
      {long && (
        <button type="button" aria-expanded={all} onClick={() => setAll((v) => !v)} className={`${textBtnCls} mt-1.5`}>
          {all ? `Show the first ${TABLE_ROWS} rows` : `Show all ${table.rows.length} rows`}
        </button>
      )}
    </div>
  );
}

const HEADING_CLS: Record<number, string> = {
  1: "text-2xl font-semibold tracking-[-0.015em]",
  2: "text-xl font-semibold tracking-[-0.01em]",
  3: "text-lg font-semibold",
  4: "text-md font-semibold",
  5: "text-base font-semibold",
  6: "text-sm font-semibold text-secondary",
};

/** With `lead`, the first sentence of an opening paragraph (or of the one after an opening heading) becomes its own paragraph. */
function withLead(blocks: Block[]): (Block | { kind: "lead"; text: string })[] {
  const at = blocks[0]?.kind === "para" ? 0 : blocks[0]?.kind === "heading" && blocks[1]?.kind === "para" ? 1 : -1;
  if (at === -1) return blocks;
  const [lead, rest] = splitLeadSentence((blocks[at] as { text: string }).text);
  return [...blocks.slice(0, at), { kind: "lead", text: lead }, ...(rest ? [{ kind: "para" as const, text: rest }] : []), ...blocks.slice(at + 1)];
}

export const SafeMarkdown = memo(function SafeMarkdown({ content, lead = false }: { content: string; lead?: boolean }) {
  const blocks = useMemo(() => (lead ? withLead(parse(content)) : parse(content)), [content, lead]);
  const numbers = useMemo(() => citationNumbers(content), [content]);
  return (
    <CitationNumbers.Provider value={numbers}>
      <div className="space-y-3.5 break-words text-md leading-[1.7] text-body [&>:is(p,ul,ol,blockquote)]:max-w-[34em]">
        {blocks.map((b, idx) => {
          const key = `b${idx}`;
          switch (b.kind) {
            case "heading": {
              const Tag = (["h2", "h3", "h4", "h5", "h6", "h6"] as const)[Math.min(Math.max(b.level, 1), 6) - 1];
              return (
                <Tag key={key} className={`pt-1.5 text-ink first:pt-0 ${HEADING_CLS[b.level]}`}>
                  {renderInline(b.text, key)}
                </Tag>
              );
            }
            case "lead":
              // 30em at 17px is the same width as the body's 34em at 15px.
              return (
                <p key={key} className="!max-w-[30em] text-pretty text-lg leading-[1.6] text-ink [&_strong]:tabular-nums">
                  {renderInline(b.text, key)}
                </p>
              );
            case "para":
              return <p key={key}>{renderInline(b.text, key)}</p>;
            case "rule":
              return <hr key={key} className="border-border" />;
            case "quote":
              return (
                <blockquote key={key} className="border-l-2 border-accent/40 bg-panel/60 py-2 pl-4 pr-3 text-body">
                  {renderInline(b.text, key)}
                </blockquote>
              );
            case "code":
              return (
                <div key={key} className="overflow-hidden rounded-lg border border-border bg-panel">
                  {b.lang && (
                    <div className="border-b border-border px-3.5 py-1.5 font-mono text-xs uppercase tracking-wide text-secondary">
                      {b.lang}
                    </div>
                  )}
                  <HScroll bar fadeFrom="from-panel" label={b.lang ? `${b.lang} code block` : "Code block"}>
                    <pre className="px-3.5 py-3 font-mono text-sm leading-relaxed text-ink">
                      <code>{b.text}</code>
                    </pre>
                  </HScroll>
                </div>
              );
            case "table":
              return <AnswerTable key={key} table={b} keyPrefix={key} />;
            case "list": {
              const ListTag = b.ordered ? "ol" : "ul";
              return (
                <ListTag
                  key={key}
                  {...(b.ordered && b.start !== 1 ? { start: b.start } : {})}
                  className={`space-y-1.5 pl-5 ${b.ordered ? "list-decimal marker:text-secondary" : "list-disc marker:text-secondary"}`}
                >
                  {b.items.map((it, n) => (
                    <li key={n} className="pl-1">
                      {renderInline(it.text, `${key}i${n}`)}
                      {it.children.length > 0 && (
                        <ul className="mt-1.5 list-[circle] space-y-1 pl-5 marker:text-secondary">
                          {it.children.map((child, m) => (
                            <li key={m} className="pl-1">
                              {renderInline(child, `${key}i${n}c${m}`)}
                            </li>
                          ))}
                        </ul>
                      )}
                    </li>
                  ))}
                </ListTag>
              );
            }
          }
        })}
      </div>
    </CitationNumbers.Provider>
  );
});
