import { describe, expect, it } from "vitest";
import { AFTER_SIGN_IN, safeNext, signInHref } from "@/lib/signInPath";

describe("signInPath", () => {
  it("keeps a page of this app to return to after signing in", () => {
    expect(safeNext("/dashboard/dash_1?tab=2")).toBe("/dashboard/dash_1?tab=2");
    expect(signInHref("/ask?run=run_1")).toBe("/signin?next=%2Fask%3Frun%3Drun_1");
  });

  it("never sends someone to another site or back to the sign-in page", () => {
    for (const next of [null, "", "https://example.com", "//example.com", "/\\example.com", "/signin?next=/ask", "ask"]) {
      expect(safeNext(next)).toBe(AFTER_SIGN_IN);
    }
  });
});
