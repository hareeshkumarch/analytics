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
    expect(html).toMatch(/<th [^>]*class="[^"]*text-right[^"]*">Amount \(INR\)/);
    expect(html).toMatch(/<td class="[^"]*text-right[^"]*"><strong[^>]*>2,900.00/);
    expect(html).toMatch(/<td class="[^"]*text-right[^"]*">70.4%/);
    expect(html).toMatch(/<td class="[^"]*text-center[^"]*">a</);
    expect(html).not.toMatch(/<td class="[^"]*text-right[^"]*">gateway/);
    expect(html).not.toMatch(/<td class="[^"]*text-right[^"]*">2026-10-01/);
    expect(renderMd("| a | b |\n|:--|--:|\n| x | y |")).toMatch(/<td class="[^"]*text-right[^"]*">y</);
  });

  it("keeps figures and dates on one line and lets a wide table scroll instead of squeezing", () => {
    const html = renderMd(
      "| Customer | Date | Amount | Status |\n|---|---|---|---|\n| C001 Acme Distribution Private Limited | 2026-10-01 | ₹3,000 | paid |",
    );
    expect(html).toMatch(/<table class="[^"]*w-max min-w-full/);
    expect(html).toMatch(/<td class="[^"]*whitespace-nowrap[^"]*">2026-10-01/);
    expect(html).toMatch(/<td class="[^"]*whitespace-nowrap[^"]*text-right[^"]*">₹3,000/);
    expect(html).toMatch(/<td class="[^"]*min-w-\[14ch\] max-w-\[28ch\][^"]*">C001/);
  });

  it("sizes a small table to its content and shortens a long one", () => {
    expect(renderMd("| Part | Amount |\n|---|---|\n| Paid | ₹6,500 |")).toMatch(/w-fit/);
    const rows = Array.from({ length: 30 }, (_, i) => `| r${i} | ${i} |`).join("\n");
    const html = renderMd(`| Row | N |\n|---|---|\n${rows}`);
    expect(html).toContain(">r9<");
    expect(html).not.toContain(">r10<");
    expect(html).toContain("Show all 30 rows");
  });

  it("renders source chips at a readable size with a 24px tap area", () => {
    const html = renderMd("Total was 50 [ev_0123456789ab].", true);
    expect(html).not.toContain("<sup");
    expect(html).toMatch(/<button[^>]*class="[^"]*h-4[^"]*text-xs[^"]*after:-inset-1/);
  });

  it("keeps neighbouring source chips far enough apart that their tap areas don't overlap", () => {
    const html = renderMd("Total was 50 [ev_0123456789ab, ev_0123456789ac][ev_0123456789ad] and 20 [ev_0123456789ae].", true);
    const margins = [...html.matchAll(/<button[^>]*class="[^"]*\b(ml-[\w.]+)/g)].map((m) => m[1]);
    expect(margins).toEqual(["ml-0.5", "ml-2", "ml-2", "ml-0.5"]);
  });

  it("handles huge strings of unclosed delimiters in linear time", () => {
    const hostile = `${"[".repeat(20_000)} ${"*".repeat(20_000)} ${"`".repeat(20_000)}`;
    const start = performance.now();
    const html = renderMd(hostile);
    const elapsedMs = performance.now() - start;
    expect(html.length).toBeGreaterThan(60_000);
    expect(elapsedMs).toBeLessThan(1000);
  });
});
