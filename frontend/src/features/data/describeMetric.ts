import { dateFormats } from "@/lib/chart";
import { isAsciiLetter, isDigit, isNumberText, isSpace, isWordChar, isoDayParts } from "@/lib/scan";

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

interface Token {
  kind: "word" | "number" | "text" | "mark";
  text: string;
}

const MARKS = [">=", "<=", "!=", "<>", "=", ">", "<", "(", ")", ",", "*", "+", "-", "/", "%", "|"];

function tokens(source: string): Token[] | null {
  const out: Token[] = [];
  let at = 0;
  while (at < source.length) {
    const ch = source[at];
    if (isSpace(ch)) {
      at += 1;
    } else if (ch === "'") {
      let text = "";
      at += 1;
      for (;;) {
        if (at >= source.length) return null;
        if (source[at] === "'" && source[at + 1] === "'") {
          text += "'";
          at += 2;
        } else if (source[at] === "'") {
          at += 1;
          break;
        } else {
          text += source[at++];
        }
      }
      out.push({ kind: "text", text });
    } else if (isDigit(ch) || (ch === "-" && isDigit(source[at + 1]))) {
      let end = at + 1;
      while (end < source.length && (isWordChar(source[end]) || source[end] === "." || ("+-".includes(source[end]) && "eE".includes(source[end - 1])))) end += 1;
      const text = source.slice(at, end);
      if (!isNumberText(text)) return null;
      out.push({ kind: "number", text });
      at = end;
    } else if (isAsciiLetter(ch) || ch === "_") {
      let end = at + 1;
      while (isWordChar(source[end]) || source[end] === ".") end += 1;
      out.push({ kind: "word", text: source.slice(at, end) });
      at = end;
    } else {
      const mark = MARKS.find((m) => source.startsWith(m, at));
      if (!mark) return null;
      out.push({ kind: "mark", text: mark });
      at += mark.length;
    }
  }
  return out;
}

const isWord = (token: Token | undefined, word: string): boolean => token?.kind === "word" && token.text.toUpperCase() === word;
const isMark = (token: Token | undefined, mark: string): boolean => token?.kind === "mark" && token.text === mark;

function splitOnWord(list: Token[], word: string): Token[][] {
  const parts: Token[][] = [[]];
  for (const token of list) {
    if (isWord(token, word)) parts.push([]);
    else parts[parts.length - 1].push(token);
  }
  return parts;
}

const FUNCTIONS = new Set(["SUM", "AVG", "MIN", "MAX", "COUNT"]);

function aggregate(list: Token[]): { func: string; distinct: boolean; argument: string } | null {
  const [name, open, ...rest] = list;
  if (name?.kind !== "word" || !FUNCTIONS.has(name.text.toUpperCase()) || !isMark(open, "(") || !isMark(rest.at(-1), ")")) return null;
  const inside = rest.slice(0, -1);
  const distinct = isWord(inside[0], "DISTINCT");
  const argument = distinct ? inside.slice(1) : inside;
  if (argument.length !== 1) return null;
  const [arg] = argument;
  const fits = (arg.kind === "word" && !arg.text.startsWith(".")) || isMark(arg, "*") || (arg.kind === "number" && arg.text === "1");
  return fits ? { func: name.text.toUpperCase(), distinct, argument: arg.text } : null;
}

function describe(expression: string, table: string): { text: string; complete: boolean } {
  const custom = { text: `A custom calculation on ${table}`, complete: false };
  const list = tokens(expression);
  if (!list) return custom;
  const [base, ...rest] = splitOnWord(list, "WHERE");
  const m = aggregate(base);
  if (!m) return custom;
  const column = columnWords(m.argument);
  let text: string;
  if (m.func === "COUNT") {
    if (m.argument === "*" || m.argument === "1") text = `Counts the rows in ${table}`;
    else if (m.distinct) text = `Counts each different ${column} in ${table}`;
    else text = `Counts the rows in ${table} where ${column} is filled in`;
  } else {
    const verb = { SUM: "Adds up", AVG: "Averages", MIN: "Finds the smallest", MAX: "Finds the largest" }[m.func as "SUM"];
    text = `${verb} ${column} in ${table}`;
  }
  if (rest.length === 0) return { text, complete: true };
  const conditions = rest.length === 1 ? splitOnWord(rest[0], "AND").map(describeCondition) : [null];
  if (conditions.some((c) => c === null)) return { text: `${text}, for the rows its formula picks`, complete: false };
  return { text: `${text}${text.includes(" where ") ? " and" : ", where"} ${conditions.join(" and ")}`, complete: true };
}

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

function describeCondition(condition: Token[]): string | null {
  const [rawField, op, ...rest] = condition;
  if (rawField?.kind !== "word" || !op) return null;
  const field = columnWords(rawField.text);
  if (isWord(op, "IS")) {
    const not = isWord(rest[0], "NOT");
    const tail = not ? rest.slice(1) : rest;
    return tail.length === 1 && isWord(tail[0], "NULL") ? `${field} is ${not ? "filled in" : "empty"}` : null;
  }
  if (isWord(op, "IN")) {
    if (!isMark(rest[0], "(") || !isMark(rest.at(-1), ")")) return null;
    const inside = rest.slice(1, -1);
    const values = inside.filter((_, i) => i % 2 === 0).map(literal);
    if (inside.some((token, i) => i % 2 === 1 && !isMark(token, ",")) || inside.length % 2 === 0 || values.some((v) => v === null)) return null;
    const shown = values.map((v) => v!.text);
    return `${field} is ${shown.length < 2 ? shown.join("") : `${shown.slice(0, -1).join(", ")} or ${shown.at(-1)}`}`;
  }
  if (op.kind !== "mark" || !(op.text in COMPARISONS) || rest.length !== 1) return null;
  const value = literal(rest[0]);
  if (value === null) return null;
  if (value.empty) return op.text === "=" ? `${field} is empty` : op.text === "!=" || op.text === "<>" ? `${field} is filled in` : null;
  return `${field} ${(value.date ? DATE_COMPARISONS : COMPARISONS)[op.text]} ${value.text}`;
}

/**
 * A single value as written in a condition, as it reads in a sentence: quoted text in curly quotes, a date in words,
 * a number or true/false as it is. Anything else isn't described.
 */
function literal(token: Token): { text: string; date?: boolean; empty?: boolean } | null {
  if (token.kind === "text") {
    if (token.text === "") return { text: "", empty: true };
    const day = isoDayParts(token.text);
    if (day && day[1] >= 1 && day[1] <= 12) return { text: dateFormats("day", [token.text]).medium(token.text), date: true };
    return { text: `“${token.text}”` };
  }
  if (token.kind === "number") return { text: token.text };
  return isWord(token, "TRUE") || isWord(token, "FALSE") ? { text: token.text.toLowerCase() } : null;
}
