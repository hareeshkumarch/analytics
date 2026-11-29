/**
 * What a metric counts, in a sentence for someone who doesn't read formulas. Covers the shapes Ledgerline proposes
 * and the Add metric form builds (SUM, AVG, MIN, MAX, COUNT, COUNT(DISTINCT), with an optional WHERE). Anything
 * else is called a custom calculation; the formula itself stays one click away.
 */
export function describeMetric(expression: string, table: string): string {
  const [base, ...rest] = expression.trim().split(/\s+WHERE\s+/i);
  const filtered = rest.length > 0;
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
  return filtered ? `${text}, for matching rows only` : text;
}
