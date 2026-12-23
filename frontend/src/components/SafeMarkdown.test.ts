import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { EvidenceContext, SafeMarkdown } from "./SafeMarkdown";

function renderMd(content: string, withHandler = false): string {
  const el = React.createElement(SafeMarkdown, { content });
  return renderToStaticMarkup(
    withHandler ? React.createElement(EvidenceContext.Provider, { value: () => {} }, el) : el,
  );
}

function classesOf(html: string, inside: string, tag: string): string {
  const open = html.lastIndexOf(`<${tag}`, html.indexOf(inside));
  const tagText = html.slice(open, html.indexOf(">", open));
  const start = tagText.indexOf('class="') + 'class="'.length;
  return tagText.slice(start, tagText.indexOf('"', start));
}

const count = (html: string, part: string): number => html.split(part).length - 1;

describe("SafeMarkdown", () => {
  it("renders formatting, safe links, evidence chips, and preserves snake_case", () => {
    const html = renderMd(
      "### Summary ###\n\nMetric `code_id` for total_revenue_usd was **100** and _margin_ grew [see docs](https://example.com/docs) [ev_0123456789ab, ev_ba9876543210]. Unsafe [bad](javascript:alert(1)).",
      true,
    );
    expect(html).toContain("<h4");
    expect(html).toContain(">Summary<");
    expect(html).toContain(">code_id</code>");
    expect(html).toContain("for total_revenue_usd was");
    expect(html).toContain("<strong");
    expect(html).toContain("<em");
    expect(html).toContain('href="https://example.com/docs"');
    expect(html).toContain('aria-label="Source 1: show the query and rows behind this figure"');
    expect(html).toContain('aria-label="Source 2: show the query and rows behind this figure"');
    expect(html).not.toContain("ev_0123456789ab");
    expect(html).toContain("Unsafe [bad](javascript:alert(1)).");
    expect(html).not.toContain('href="javascript:');
  });

  it("parses level 5-6 headings and separates adjacent unlinked citations", () => {
    const html = renderMd("##### Subhead\n\nTotal was 50 [ev_0123456789ab, ev_ba9876543210].", false);
    expect(html).toContain("<h6");
    expect(html).toContain(">Subhead<");
    expect(html).toContain(">1,<");
    expect(html).toContain(">2<");
  });

  it("follows table alignment markers and right-aligns columns of figures", () => {
    const html = renderMd(
      "| Fee type | Amount (INR) | Share | Date | Note |\n|---|---|---|---|:---:|\n| gateway | **2,900.00** [ev_0123456789ab] | 70.4% | 2026-10-01 | a |\n| platform | ₹1,220.00 | — | 2026-10-02 | b |",
    );
    expect(classesOf(html, ">Amount (INR)", "th")).toContain("text-right");
    expect(classesOf(html, "2,900.00", "td")).toContain("text-right");
    expect(classesOf(html, ">70.4%", "td")).toContain("text-right");
    expect(classesOf(html, ">a<", "td")).toContain("text-center");
    expect(classesOf(html, ">gateway", "td")).not.toContain("text-right");
    expect(classesOf(html, ">2026-10-01", "td")).not.toContain("text-right");
    expect(classesOf(renderMd("| a | b |\n|:--|--:|\n| x | y |"), ">y<", "td")).toContain("text-right");
  });

  it("keeps figures and dates on one line and lets a wide table scroll instead of squeezing", () => {
    const html = renderMd(
      "| Customer | Date | Amount | Status |\n|---|---|---|---|\n| C001 Acme Distribution Private Limited | 2026-10-01 | ₹3,000 | paid |",
    );
    expect(classesOf(html, "<thead", "table")).toContain("w-max min-w-full");
    expect(classesOf(html, ">2026-10-01", "td")).toContain("whitespace-nowrap");
    expect(classesOf(html, ">₹3,000", "td")).toContain("whitespace-nowrap");
    expect(classesOf(html, ">₹3,000", "td")).toContain("text-right");
    expect(classesOf(html, ">C001", "td")).toContain("min-w-[14ch] max-w-[28ch]");
  });

  it("sizes a small table to its content and shortens a long one", () => {
    expect(renderMd("| Part | Amount |\n|---|---|\n| Paid | ₹6,500 |")).toContain("w-fit");
    const rows = Array.from({ length: 30 }, (_, i) => `| r${i} | ${i} |`).join("\n");
    const html = renderMd(`| Row | N |\n|---|---|\n${rows}`);
    expect(html).toContain(">r9<");
    expect(html).not.toContain(">r10<");
    expect(html).toContain("Show all 30 rows");
  });

  it("renders source chips at a readable size with a 24px tap area", () => {
    const html = renderMd("Total was 50 [ev_0123456789ab].", true);
    expect(html).not.toContain("<sup");
    expect(classesOf(html, ">1</button", "button")).toContain("text-xs");
    expect(classesOf(html, ">1</button", "button")).toContain("after:-inset-[3px]");
  });

  it("handles huge strings of unclosed delimiters in linear time", () => {
    const hostile = `${"[".repeat(20_000)} ${"*".repeat(20_000)} ${"`".repeat(20_000)}`;
    const start = performance.now();
    const html = renderMd(hostile);
    const elapsedMs = performance.now() - start;
    expect(html.length).toBeGreaterThan(60_000);
    expect(elapsedMs).toBeLessThan(1000);
  });

  it("keeps a numbered list together across blank lines and starts where the model started", () => {
    const spaced = renderMd("Top stores:\n\n1. North\n\n2. South\n\n3. East");
    expect(count(spaced, "<ol")).toBe(1);
    expect(count(spaced, "<li")).toBe(3);
    expect(spaced).not.toContain("start=");
    expect(renderMd("3. Third")).toContain('start="3"');
    const split = renderMd("1. First\n\nA paragraph.\n\n2. Second");
    expect(count(split, "<ol")).toBe(2);
    expect(split).toContain('start="2"');
  });
});
