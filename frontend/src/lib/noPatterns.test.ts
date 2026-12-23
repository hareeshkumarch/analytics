import { readdirSync, readFileSync } from "node:fs";
import { join, relative } from "node:path";
import ts from "typescript";
import { describe, expect, it } from "vitest";

const ROOT = join(__dirname, "..", "..");
const FOLDERS = ["src", "tests"];
const SKIPPED = new Set(["node_modules", ".next"]);
const SOURCE_ENDINGS = [".ts", ".tsx", ".mjs", ".js"];

function sourceFiles(folder: string): string[] {
  return readdirSync(folder, { withFileTypes: true }).flatMap((entry) => {
    const path = join(folder, entry.name);
    if (entry.isDirectory()) return SKIPPED.has(entry.name) ? [] : sourceFiles(path);
    return SOURCE_ENDINGS.some((ending) => entry.name.endsWith(ending)) ? [path] : [];
  });
}

function patternsIn(path: string): string[] {
  const source = ts.createSourceFile(path, readFileSync(path, "utf8"), ts.ScriptTarget.Latest, true);
  const found: string[] = [];
  const visit = (node: ts.Node) => {
    const built = (ts.isNewExpression(node) || ts.isCallExpression(node)) && node.expression.getText(source) === "RegExp";
    if (node.kind === ts.SyntaxKind.RegularExpressionLiteral || built) {
      const { line } = source.getLineAndCharacterOfPosition(node.getStart(source));
      found.push(`${relative(ROOT, path)}:${line + 1}`);
    }
    ts.forEachChild(node, visit);
  };
  visit(source);
  return found;
}

describe("the frontend reads text without patterns", () => {
  it("has no regular expressions", () => {
    const found = FOLDERS.flatMap((folder) => sourceFiles(join(ROOT, folder))).flatMap(patternsIn);
    expect(found).toEqual([]);
  });
});
