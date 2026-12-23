const EVIDENCE_PREFIX = "ev_";
const EVIDENCE_HEX_CHARS = 12;
const EVIDENCE_ID_CHARS = EVIDENCE_PREFIX.length + EVIDENCE_HEX_CHARS;
const HEX = "0123456789abcdef";
const CURRENCY_SIGNS = new Set(
  "$\xa2\xa3\xa4\xa5\u058f\u060b\u07fe\u07ff\u09f2\u09f3\u09fb\u0af1\u0bf9\u0e3f\u17db\u20a0\u20a1\u20a2\u20a3\u20a4\u20a5\u20a6\u20a7\u20a8\u20a9\u20aa\u20ab\u20ac\u20ad\u20ae\u20af\u20b0\u20b1\u20b2\u20b3\u20b4\u20b5\u20b6\u20b7\u20b8\u20b9\u20ba\u20bb\u20bc\u20bd\u20be\u20bf\u20c0\ua838\ufdfc\ufe69\uff04\uffe0\uffe1\uffe5\uffe6\u{11fdd}\u{11fde}\u{11fdf}\u{11fe0}\u{1e2ff}\u{1ecb0}",
);

export const isDigit = (ch: string | undefined): boolean => ch !== undefined && ch.length === 1 && ch >= "0" && ch <= "9";
export const isAsciiLetter = (ch: string | undefined): boolean =>
  ch !== undefined && ch.length === 1 && ((ch >= "a" && ch <= "z") || (ch >= "A" && ch <= "Z"));
export const isWordChar = (ch: string | undefined): boolean => isDigit(ch) || isAsciiLetter(ch) || ch === "_";
export const isSpace = (ch: string | undefined): boolean => ch !== undefined && ch !== "" && ch.trim() === "";
export const isUpper = (ch: string | undefined): boolean => ch !== undefined && ch !== ch.toLowerCase() && ch === ch.toUpperCase();
export const isLetter = (ch: string | undefined): boolean => ch !== undefined && ch.toLowerCase() !== ch.toUpperCase();
export const isCurrencySign = (ch: string | undefined): boolean => ch !== undefined && CURRENCY_SIGNS.has(ch);
export const allDigits = (text: string): boolean => text.length > 0 && [...text].every(isDigit);

export function isEvidenceId(text: string): boolean {
  return (
    text.length === EVIDENCE_ID_CHARS &&
    text.startsWith(EVIDENCE_PREFIX) &&
    [...text.slice(EVIDENCE_PREFIX.length)].every((ch) => HEX.includes(ch))
  );
}

export function evidenceIdsIn(text: string): string[] {
  const found: string[] = [];
  let at = text.indexOf(EVIDENCE_PREFIX);
  while (at >= 0) {
    const candidate = text.slice(at, at + EVIDENCE_ID_CHARS);
    if (isEvidenceId(candidate)) {
      found.push(candidate);
      at += EVIDENCE_ID_CHARS;
    } else {
      at += 1;
    }
    at = text.indexOf(EVIDENCE_PREFIX, at);
  }
  return found;
}

/** A citation group such as "[ev_…, ev_…]" starting at `start`: its ids and where it ends. */
export function citationAt(text: string, start: number): { ids: string[]; end: number } | null {
  if (text[start] !== "[") return null;
  const ids: string[] = [];
  let at = start + 1;
  for (;;) {
    const id = text.slice(at, at + EVIDENCE_ID_CHARS);
    if (!isEvidenceId(id)) return null;
    ids.push(id);
    at += EVIDENCE_ID_CHARS;
    let after = at;
    while (isSpace(text[after])) after += 1;
    if (text[at] === "]") return { ids, end: at + 1 };
    if (text[after] !== ",") return null;
    at = after + 1;
    while (isSpace(text[at])) at += 1;
  }
}

/** The text with every citation group, and the spaces just before it, taken out. */
export function withoutCitations(text: string): string {
  let out = "";
  let at = 0;
  while (at < text.length) {
    let start = at;
    while (isSpace(text[start])) start += 1;
    const citation = citationAt(text, start);
    if (citation) {
      at = citation.end;
      continue;
    }
    out += text[at];
    at += 1;
  }
  return out;
}

export const collapseSpaces = (text: string): string => text.split("").reduce((out, ch) => (isSpace(ch) ? (out.endsWith(" ") ? out : `${out} `) : out + ch), "");

export const words = (text: string): string[] => collapseSpaces(text).trim().split(" ").filter(Boolean);

export function trimEnd(text: string, drop: (ch: string) => boolean): string {
  let end = text.length;
  while (end > 0 && drop(text[end - 1])) end -= 1;
  return text.slice(0, end);
}

export function dropPrefix(text: string, prefix: string): string {
  return text.startsWith(prefix) ? text.slice(prefix.length) : text;
}

export function dropSuffix(text: string, suffix: string): string {
  return text.endsWith(suffix) ? text.slice(0, -suffix.length) : text;
}

export function capitalized(text: string): string {
  return text ? text[0].toUpperCase() + text.slice(1) : text;
}

export function titleWords(text: string): string {
  return text
    .split("")
    .map((ch, index) => (isWordChar(ch) && !isWordChar(text[index - 1]) ? ch.toUpperCase() : ch))
    .join("");
}

function digitsFrom(text: string, start: number): number {
  let at = start;
  while (isDigit(text[at])) at += 1;
  return at;
}

export function isWholeNumberText(text: string): boolean {
  const start = text.startsWith("-") ? 1 : 0;
  return digitsFrom(text, start) === text.length && text.length > start;
}

export function isNumberText(text: string): boolean {
  let at = text.startsWith("-") ? 1 : 0;
  const whole = digitsFrom(text, at);
  if (whole === at) return false;
  at = whole;
  if (text[at] === ".") {
    const fraction = digitsFrom(text, at + 1);
    if (fraction === at + 1) return false;
    at = fraction;
  }
  if (text[at] === "e" || text[at] === "E") {
    at += 1;
    if (text[at] === "+" || text[at] === "-") at += 1;
    const power = digitsFrom(text, at);
    if (power === at) return false;
    at = power;
  }
  return at === text.length;
}

export function slug(text: string, limit: number): string {
  const pieces = [...text.toLowerCase()].map((ch) => (isDigit(ch) || (ch >= "a" && ch <= "z") ? ch : " "));
  return trimEnd(words(pieces.join("")).join("-").slice(0, limit), (ch) => ch === "-");
}

function fixedDigits(text: string, sizes: number[]): number[] | null {
  const parts = text.split("-");
  if (parts.length !== sizes.length || parts.some((part, i) => part.length !== sizes[i] || !allDigits(part))) return null;
  return parts.map(Number);
}

export const isoDayParts = (text: string): number[] | null => fixedDigits(text, [4, 2, 2]);
export const isoMonthParts = (text: string): number[] | null => fixedDigits(text, [4, 2]);
export const nameWords = (field: string): string[] => words(field.replaceAll("_", " "));
