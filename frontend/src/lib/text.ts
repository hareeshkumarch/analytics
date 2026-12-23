import { citationAt, collapseSpaces, evidenceIdsIn, isCurrencySign, isDigit, isSpace, isUpper, isWordChar, withoutCitations } from "@/lib/scan";

const MAX_HEADING_LEVEL = 6;
const ABBREVIATIONS = ["e.g", "i.e", "vs", "approx", "incl", "Inc", "Ltd", "Co", "No", "Mr", "Mrs", "Ms", "Dr", "St"];
const SENTENCE_ENDS = ".!?";
const OPENING_MARKS = "\"“(";

export function citationNumbers(markdown: string): Map<string, number> {
  const numbers = new Map<string, number>();
  for (const id of evidenceIdsIn(markdown)) {
    if (!numbers.has(id)) numbers.set(id, numbers.size + 1);
  }
  return numbers;
}

export function stripEvidenceIds(markdown: string): string {
  return withoutCitations(markdown);
}

function headingBody(line: string): string | null {
  const trimmed = line.trimStart();
  let level = 0;
  while (trimmed[level] === "#") level += 1;
  return level >= 1 && level <= MAX_HEADING_LEVEL && isSpace(trimmed[level]) ? trimmed.slice(level).trimStart() : null;
}

function bulletBody(line: string): string | null {
  const trimmed = line.trimStart();
  return "-*+".includes(trimmed[0] ?? "x") && isSpace(trimmed[1]) ? trimmed.slice(1).trimStart() : null;
}

function numberedBody(line: string): string | null {
  const trimmed = line.trimStart();
  let digits = 0;
  while (isDigit(trimmed[digits])) digits += 1;
  return digits > 0 && ".)".includes(trimmed[digits] ?? "x") && isSpace(trimmed[digits + 1]) ? trimmed.slice(digits + 1).trimStart() : null;
}

function withoutMarks(text: string, marks: string): string {
  return [...text].filter((ch) => !marks.includes(ch)).join("");
}

function withoutRules(text: string): string {
  let out = "";
  let at = 0;
  while (at < text.length) {
    let end = at;
    while (text[end] === "-") end += 1;
    if (end - at >= 3) {
      out += " ";
      at = end;
    } else {
      out += text[at];
      at += 1;
    }
  }
  return out;
}

function firstSentence(text: string): string {
  for (let at = 0; at < text.length; at += 1) {
    if (SENTENCE_ENDS.includes(text[at]) && isSpace(text[at + 1])) return text.slice(0, at + 1);
  }
  return text;
}

/**
 * The first sentence of an answer as plain text, for previews. Heading lines are skipped so a
 * "## Summary" heading doesn't run into the sentence after it; they're used only when nothing else is left.
 */
export function excerptMarkdown(markdown: string | undefined, max = 240): string {
  if (!markdown) return "";
  const lines = stripEvidenceIds(markdown).split("\n").map((line) => (line.endsWith("\r") ? line.slice(0, -1) : line));
  const body = lines.filter((line) => headingBody(line) === null);
  const source = body.some((line) => line.trim()) ? body : lines;
  const plain = source.map((line) => headingBody(line) ?? bulletBody(line) ?? line.trimStart()).join("\n");
  const text = firstSentence(collapseSpaces(withoutRules(withoutMarks(plain, "*_`>|"))).trim());
  return text.length > max ? `${text.slice(0, max).trimEnd()}…` : text;
}

/** Parse a `[ev_..., ev_...]` citation group starting at `start`, returning the IDs and end index. */
export function parseEvidenceCitation(text: string, start: number): { ids: string[]; end: number } | null {
  return citationAt(text, start);
}

function endsWithAbbreviation(text: string): boolean {
  const last = text[text.length - 1];
  if (isUpper(last) && !isWordChar(text[text.length - 2])) return true;
  return ABBREVIATIONS.some((word) => text.endsWith(word) && !isWordChar(text[text.length - word.length - 1]));
}

function count(text: string, mark: string): number {
  return text.split(mark).length - 1;
}

const balanced = (text: string) => count(text, "**") % 2 === 0 && count(text, "`") % 2 === 0;

function startsSentence(ch: string | undefined): boolean {
  return ch !== undefined && (isUpper(ch) || isCurrencySign(ch) || isDigit(ch) || OPENING_MARKS.includes(ch));
}

/** Split a markdown paragraph after its first sentence, never inside bold or code, nor at "e.g." or an initial. */
export function splitLeadSentence(text: string): [string, string] {
  for (let at = 0; at < text.length; at += 1) {
    if (!SENTENCE_ENDS.includes(text[at]) || !isSpace(text[at + 1])) continue;
    let next = at + 1;
    while (isSpace(text[next])) next += 1;
    if (!startsSentence(text[next])) continue;
    const head = text.slice(0, at + 1);
    if (text[at] === "." && endsWithAbbreviation(text.slice(0, at))) continue;
    if (!balanced(head)) continue;
    return [head, text.slice(at + 1).trim()];
  }
  return [text, ""];
}

function tightPunctuation(text: string): string {
  let out = "";
  for (let at = 0; at < text.length; at += 1) {
    if (isSpace(text[at])) {
      let end = at;
      while (isSpace(text[end])) end += 1;
      if (".,;:!?".includes(text[end] ?? "x")) {
        at = end - 1;
        continue;
      }
    }
    out += text[at];
  }
  return out;
}

/**
 * The sentence of an answer that cites `evidenceId`, without citations or markdown, so the evidence sheet can quote
 * what was clicked. Null when the citation sits in a table or isn't found.
 */
export function citedSentence(markdown: string, evidenceId: string): string | null {
  for (let index = markdown.indexOf("[ev_"); index >= 0; index = markdown.indexOf("[ev_", index + 1)) {
    const close = markdown.indexOf("]", index);
    if (close < 0) break;
    if (!markdown.slice(index + 1, close).split(",").some((id) => id.trim() === evidenceId)) continue;
    const lineStart = markdown.lastIndexOf("\n", index) + 1;
    const lineEnd = markdown.indexOf("\n", index);
    const line = markdown.slice(lineStart, lineEnd === -1 ? undefined : lineEnd);
    if (line.trimStart().startsWith("|")) return null;
    let at = index - lineStart;
    let rest = line;
    for (;;) {
      const [head, tail] = splitLeadSentence(rest);
      const used = rest.indexOf(tail, head.length);
      if (!tail || at < head.length || used === -1) {
        const stripped = stripEvidenceIds(head);
        const body = headingBody(stripped) ?? bulletBody(stripped) ?? numberedBody(stripped) ?? stripped;
        const text = tightPunctuation(withoutMarks(body, "*_`")).trim();
        return text || null;
      }
      at -= used;
      rest = tail;
    }
  }
  return null;
}
