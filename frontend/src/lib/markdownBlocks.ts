import { allDigits, isAsciiLetter, isCurrencySign, isDigit, isLetter, isSpace, isUpper, isWordChar } from "@/lib/scan";

const MAX_HEADING_LEVEL = 6;
const SIGNS = "-+−";
const SCALE_LETTERS = "kKmMbB";
const EMPTY_CELLS = new Set(["", "—", "–", "-", "n/a", "N/A"]);
const MONTH_WORD_CHARS: [number, number] = [3, 9];

export function normalizeLineBreaks(text: string): string {
  return text.replaceAll("\r\n", "\n").replaceAll("\r", "\n");
}

export function fenceOf(trimmed: string): { marker: string; lang: string } | null {
  const marker = trimmed.startsWith("```") ? "```" : trimmed.startsWith("~~~") ? "~~~" : "";
  if (!marker) return null;
  let at = marker.length;
  while (isSpace(trimmed[at])) at += 1;
  let end = at;
  while (end < trimmed.length && (isWordChar(trimmed[end]) || trimmed[end] === "+" || trimmed[end] === "-")) end += 1;
  return { marker, lang: trimmed.slice(at, end) };
}

export function headingOf(trimmed: string): { level: number; text: string } | null {
  let level = 0;
  while (trimmed[level] === "#") level += 1;
  if (level < 1 || level > MAX_HEADING_LEVEL || !isSpace(trimmed[level])) return null;
  return { level, text: trimmed.slice(level).trimStart() };
}

export function isRule(trimmed: string, marks = "-*_"): boolean {
  return trimmed.length >= 3 && marks.includes(trimmed[0]) && [...trimmed].every((ch) => ch === trimmed[0]);
}

export function startsTableRule(trimmed: string): boolean {
  let at = trimmed.startsWith("|") ? 1 : 0;
  while (isSpace(trimmed[at])) at += 1;
  if (trimmed[at] === ":") at += 1;
  return trimmed[at] === "-" && trimmed[at + 1] === "-";
}

export function withoutQuoteMark(trimmed: string): string {
  const body = trimmed.startsWith(">") ? trimmed.slice(1) : trimmed;
  return isSpace(body[0]) ? body.slice(1) : body;
}

export interface ListLine {
  indent: string;
  marker: string;
  text: string;
}

export function listLine(line: string): ListLine | null {
  let at = 0;
  while (isSpace(line[at])) at += 1;
  const indent = line.slice(0, at);
  let end = at;
  if ("-*+".includes(line[at] ?? "x")) {
    end = at + 1;
  } else {
    while (isDigit(line[end])) end += 1;
    if (end === at || !".)".includes(line[end] ?? "x")) return null;
    end += 1;
  }
  if (!isSpace(line[end])) return null;
  let text = end;
  while (isSpace(line[text])) text += 1;
  return { indent, marker: line.slice(at, end), text: line.slice(text) };
}

export const isOrderedMarker = (marker: string): boolean => [...marker].some(isDigit);

export const startsIndented = (line: string): boolean => isSpace(line[0]) && isSpace(line[1]);

export function endsParagraph(trimmed: string): boolean {
  if (trimmed.startsWith("```") || trimmed.startsWith("~~~") || trimmed.startsWith(">") || trimmed.startsWith("|")) return true;
  let level = 0;
  while (trimmed[level] === "#") level += 1;
  if (level >= 1 && level <= MAX_HEADING_LEVEL && isSpace(trimmed[level])) return true;
  return isRule(trimmed, "-*");
}

export function splitRow(line: string): string[] {
  let body = line.trim();
  if (body.startsWith("|")) body = body.slice(1);
  if (body.endsWith("|")) body = body.slice(0, -1);
  return body.split("|").map((cell) => cell.trim());
}

export function plainCell(cell: string): string {
  let out = "";
  let at = 0;
  while (at < cell.length) {
    if (cell.startsWith("[ev_", at)) {
      const close = cell.indexOf("]", at);
      if (close >= 0) {
        at = close + 1;
        continue;
      }
    }
    if (!"*_`".includes(cell[at])) out += cell[at];
    at += 1;
  }
  return out.trim();
}

export const isEmptyCell = (cell: string): boolean => EMPTY_CELLS.has(cell);

/** Figures such as "2,900.00", "₹1,220", "-4.5%", "INR 12K" or "(300)". */
export function isNumericCell(cell: string): boolean {
  let at = 0;
  if (SIGNS.includes(cell[at] ?? "x")) at += 1;
  if (cell[at] === "(") at += 1;
  if (isCurrencySign(cell[at])) at += 1;
  else if ([0, 1, 2].every((offset) => isUpper(cell[at + offset]) && isAsciiLetter(cell[at + offset]))) at += 3;
  if (isSpace(cell[at])) at += 1;
  if (SIGNS.includes(cell[at] ?? "x")) at += 1;
  if (!isDigit(cell[at])) return false;
  while (at < cell.length && (isDigit(cell[at]) || cell[at] === "," || cell[at] === "." || isSpace(cell[at]))) at += 1;
  if (cell[at] === ")") at += 1;
  if (isSpace(cell[at])) at += 1;
  if (cell[at] === "%" || SCALE_LETTERS.includes(cell[at] ?? "x") || isCurrencySign(cell[at])) at += 1;
  return at === cell.length;
}

function isIsoMoment(text: string): boolean {
  const digits = (from: number, count: number) => allDigits(text.slice(from, from + count)) && text.slice(from, from + count).length === count;
  if (!(digits(0, 4) && text[4] === "-" && digits(5, 2))) return false;
  let at = 7;
  if (text[at] === "-") {
    if (!digits(at + 1, 2)) return false;
    at += 3;
  }
  if (at === text.length) return true;
  if (!(text[at] === "T" || text[at] === " ") || !digits(at + 1, 2) || text[at + 3] !== ":" || !digits(at + 4, 2)) return false;
  at += 6;
  if (at === text.length) return true;
  return text[at] === ":" && digits(at + 1, 2) && at + 3 === text.length;
}

const isMonthWord = (word: string): boolean =>
  word.length >= MONTH_WORD_CHARS[0] && word.length <= MONTH_WORD_CHARS[1] && [...word].every(isLetter);
const trailing = (word: string, mark: string): string => (word.endsWith(mark) ? word.slice(0, -1) : word);
const isYear = (word: string): boolean => word.length === 4 && allDigits(word);
const isDayNumber = (word: string): boolean => word.length >= 1 && word.length <= 2 && allDigits(word);

/** Dates such as "2026-10-01", "2026-10", "2026-10-01 14:00", "1 Oct 2026", "Oct 1, 2026" or "October 2026". */
export function isDateCell(cell: string): boolean {
  if (isIsoMoment(cell)) return true;
  const parts = cell.split(" ");
  if (parts.some((part) => part === "")) return false;
  if (parts.length === 2) return isMonthWord(parts[0]) && isYear(parts[1]);
  if (parts.length !== 3) return false;
  const [first, second, year] = parts;
  if (!isYear(year)) return false;
  if (isDayNumber(first)) return isMonthWord(trailing(trailing(second, ","), "."));
  return isMonthWord(trailing(first, ".")) && isDayNumber(trailing(second, ","));
}
