/**
 * What a metric counts, in a sentence for someone who doesn't read formulas, including which rows it counts. Covers
 * the shapes Stitch proposes and the Add metric form builds (SUM, AVG, MIN, MAX, COUNT, COUNT(DISTINCT), with an
 * optional WHERE of conditions joined by AND). Anything else is called a custom calculation; the formula itself
 * stays one click away.
 */
export function describeMetric(expression: string, table: string): string {
  const [base, ...rest] = expression.trim().split(/\s+WHERE\s+/i);
  const m = /^(SUM|AVG|MIN|MAX|COUNT)\s*\(\s*(DISTINCT\s+)?([A-Za-z_][\w.]*|\*|1)\s*\)$/i.exec(base ?? "");
  if (!m) return `A custom calculation on ${table}`;
  const func = m[1].toUpperCase();
  const column = m[3];
  let text: string;
  if (func === "COUNT") {
    if (column === "*" || column === "1") text = `Counts the rows in ${table}`;
    else if (m[2]) text = `Counts each different ${column} in ${table}`;
    else text = `Counts the rows in ${table} where ${column} is filled in`;
  } else {
    const verb = { SUM: "Adds up", AVG: "Averages", MIN: "Finds the smallest", MAX: "Finds the largest" }[func as "SUM"];
    text = `${verb} ${column} in ${table}`;
  }
  if (rest.length === 0) return text;
  const conditions = splitOutsideQuotes(rest.join(" WHERE "), " AND ").map(describeCondition);
  if (conditions.some((c) => c === null)) return `${text}, for matching rows only`;
  return `${text}${text.includes(" where ") ? " and" : ", where"} ${conditions.join(" and ")}`;
}

const CONDITION_RE = /^([A-Za-z_][\w.]*)\s+(=|!=|>=|<=|>|<|IN|IS NOT NULL|IS NULL)\s*(.*)$/i;

const COMPARISONS: Record<string, string> = {
  "=": "is",
  "!=": "is not",
  ">": "is more than",
  ">=": "is at least",
  "<": "is less than",
  "<=": "is at most",
};

function describeCondition(condition: string): string | null {
  const m = CONDITION_RE.exec(condition.trim());
  if (!m) return null;
  const [, field, rawOp, rest] = m;
  const op = rawOp.toUpperCase();
  if (op === "IS NULL" || op === "IS NOT NULL") return rest ? null : `${field} is ${op === "IS NULL" ? "empty" : "filled in"}`;
  if (op === "IN") {
    const inner = /^\((.*)\)$/.exec(rest.trim());
    if (!inner) return null;
    const values = splitOutsideQuotes(inner[1], ",").map(literal);
    if (values.some((v) => v === null)) return null;
    return `${field} is ${values.length < 2 ? values.join("") : `${values.slice(0, -1).join(", ")} or ${values.at(-1)}`}`;
  }
  const value = literal(rest);
  return value === null ? null : `${field} ${COMPARISONS[op]} ${value}`;
}

/** A single value as written in a condition: quoted text, a number, or TRUE/FALSE. Anything else isn't described. */
function literal(text: string): string | null {
  const t = text.trim();
  if (/^'(?:[^']|'')*'$/.test(t)) return t.slice(1, -1).replace(/''/g, "'");
  if (/^-?\d+(?:\.\d+)?(?:e[+-]?\d+)?$/i.test(t)) return t;
  return /^(TRUE|FALSE)$/i.test(t) ? t.toLowerCase() : null;
}

/** Splits on a separator, except inside single-quoted values ('' is a quote inside a value). */
function splitOutsideQuotes(text: string, separator: string): string[] {
  const parts: string[] = [];
  let quoted = false;
  let start = 0;
  for (let i = 0; i < text.length; i++) {
    if (text[i] === "'") quoted = !quoted;
    else if (!quoted && text.startsWith(separator, i)) {
      parts.push(text.slice(start, i));
      start = i + separator.length;
      i = start - 1;
    }
  }
  parts.push(text.slice(start));
  return parts;
}
