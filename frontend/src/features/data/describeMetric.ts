import { dateFormats } from "@/lib/chart";

/**
 * What a metric counts, in a sentence for someone who doesn't read formulas, including which rows it counts. Covers
 * the shapes Stitch proposes and the Add metric form builds (SUM, AVG, MIN, MAX, COUNT, COUNT(DISTINCT), with an
 * optional WHERE of conditions joined by AND). Values read as values ("status is “paid”", "on or after Oct 1, 2026") and
 * column names as words ("amount (INR)"). When a condition can't be put into words the sentence says so, and
 * `needsFormula` tells the table to show the formula beside it instead of hiding it behind "Show formulas".
 */
export function describeMetric(expression: string, table: string): string {
  return describe(expression, table).text;
}

/** True when the sentence can't say exactly which rows are counted, so the formula should be shown with it. */
export function needsFormula(expression: string): boolean {
  return !describe(expression, "").complete;
}

const CURRENCIES = new Set(["inr", "usd", "eur", "gbp", "jpy", "cny", "aud", "cad", "sgd", "aed", "chf"]);

/** A column name as words: "amount_inr" → "amount (INR)", "customer_id" → "customer ID", "orders.amount" → "amount". */
export function columnWords(column: string): string {
  const words = column.split(".").pop()!.split("_").filter(Boolean);
  const currency = words.length > 1 && CURRENCIES.has(words[words.length - 1].toLowerCase()) ? words.pop()!.toUpperCase() : null;
  const text = words.map((w) => (w.toLowerCase() === "id" ? "ID" : w)).join(" ");
  return currency ? `${text} (${currency})` : text;
}

function describe(expression: string, table: string): { text: string; complete: boolean } {
  const [base, ...rest] = expression.trim().split(/\s+WHERE\s+/i);
  const m = /^(SUM|AVG|MIN|MAX|COUNT)\s*\(\s*(DISTINCT\s+)?([A-Za-z_][\w.]*|\*|1)\s*\)$/i.exec(base ?? "");
  if (!m) return { text: `A custom calculation on ${table}`, complete: false };
  const func = m[1].toUpperCase();
  const column = columnWords(m[3]);
  let text: string;
  if (func === "COUNT") {
    if (m[3] === "*" || m[3] === "1") text = `Counts the rows in ${table}`;
    else if (m[2]) text = `Counts each different ${column} in ${table}`;
    else text = `Counts the rows in ${table} where ${column} is filled in`;
  } else {
    const verb = { SUM: "Adds up", AVG: "Averages", MIN: "Finds the smallest", MAX: "Finds the largest" }[func as "SUM"];
    text = `${verb} ${column} in ${table}`;
  }
  if (rest.length === 0) return { text, complete: true };
  const conditions = splitOutsideQuotes(rest.join(" WHERE "), " AND ").map(describeCondition);
  if (conditions.some((c) => c === null)) return { text: `${text}, for the rows its formula picks`, complete: false };
  return { text: `${text}${text.includes(" where ") ? " and" : ", where"} ${conditions.join(" and ")}`, complete: true };
}

const CONDITION_RE = /^([A-Za-z_][\w.]*)\s+(=|!=|<>|>=|<=|>|<|IN|IS NOT NULL|IS NULL)\s*(.*)$/i;

const COMPARISONS: Record<string, string> = {
  "=": "is",
  "!=": "is not",
  "<>": "is not",
  ">": "is more than",
  ">=": "is at least",
  "<": "is less than",
  "<=": "is at most",
};

const DATE_COMPARISONS: Record<string, string> = {
  "=": "is on",
  "!=": "is not on",
  "<>": "is not on",
  ">": "is after",
  ">=": "is on or after",
  "<": "is before",
  "<=": "is on or before",
};

function describeCondition(condition: string): string | null {
  const m = CONDITION_RE.exec(condition.trim());
  if (!m) return null;
  const [, rawField, rawOp, rest] = m;
  const field = columnWords(rawField);
  const op = rawOp.toUpperCase();
  if (op === "IS NULL" || op === "IS NOT NULL") return rest ? null : `${field} is ${op === "IS NULL" ? "empty" : "filled in"}`;
  if (op === "IN") {
    const inner = /^\((.*)\)$/.exec(rest.trim());
    if (!inner) return null;
    const values = splitOutsideQuotes(inner[1], ",").map(literal);
    if (values.some((v) => v === null)) return null;
    const shown = values.map((v) => v!.text);
    return `${field} is ${shown.length < 2 ? shown.join("") : `${shown.slice(0, -1).join(", ")} or ${shown.at(-1)}`}`;
  }
  const value = literal(rest);
  if (value === null) return null;
  if (value.empty) return op === "=" ? `${field} is empty` : op === "!=" || op === "<>" ? `${field} is filled in` : null;
  return `${field} ${(value.date ? DATE_COMPARISONS : COMPARISONS)[op]} ${value.text}`;
}

/**
 * A single value as written in a condition, as it reads in a sentence: quoted text in curly quotes, a date in words,
 * a number or true/false as it is. Anything else isn't described.
 */
function literal(source: string): { text: string; date?: boolean; empty?: boolean } | null {
  const t = source.trim();
  if (/^'(?:[^']|'')*'$/.test(t)) {
    const value = t.slice(1, -1).replace(/''/g, "'");
    if (value === "") return { text: "", empty: true };
    const day = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
    if (day && Number(day[2]) >= 1 && Number(day[2]) <= 12) return { text: dateFormats("day", [value]).medium(value), date: true };
    return { text: `“${value}”` };
  }
  if (/^-?\d+(?:\.\d+)?(?:e[+-]?\d+)?$/i.test(t)) return { text: t };
  return /^(TRUE|FALSE)$/i.test(t) ? { text: t.toLowerCase() } : null;
}

/** Splits on a separator (any letter case), except inside single-quoted values ('' is a quote inside a value). */
function splitOutsideQuotes(text: string, separator: string): string[] {
  const parts: string[] = [];
  const sep = separator.toUpperCase();
  let quoted = false;
  let start = 0;
  for (let i = 0; i < text.length; i++) {
    if (text[i] === "'") quoted = !quoted;
    else if (!quoted && text.slice(i, i + sep.length).toUpperCase() === sep) {
      parts.push(text.slice(start, i));
      start = i + sep.length;
      i = start - 1;
    }
  }
  parts.push(text.slice(start));
  return parts;
}
