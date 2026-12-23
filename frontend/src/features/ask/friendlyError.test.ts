import { describe, expect, it } from "vitest";
import { failureLook, friendlyError, stepLabel } from "./askTypes";

describe("friendlyError", () => {
  it("sends setup problems to the page that fixes them, without a retry", () => {
    expect(friendlyError("setup_required: no eligible model").next).toBe("settings");
    expect(friendlyError("New questions are paused: maintenance").next).toBe("settings");
    expect(friendlyError("Semantic definitions are not approved for this snapshot").next).toBe("data");
  });

  it("offers a retry where a second try can succeed", () => {
    expect(friendlyError("Provider call timed out after 60s").next).toBe("retry");
    expect(friendlyError("All eligible provider circuits are currently open").next).toBe("retry");
    expect(friendlyError("The step failed with an unexpected KeyError; details are in the server log.")).toEqual({
      title: "Something went wrong while answering",
      hint: "Try again. If it happens again, the server log has the details.",
      next: "retry",
      showRaw: false,
    });
  });

  it("offers Quick mode when a question hits the spending limit", () => {
    expect(friendlyError("Run budget exhausted: cost ceiling reached").next).toBe("quick");
  });

  it("treats a message it doesn't recognise as this data not answering, in the server's own words, with no retry", () => {
    const info = friendlyError("Query references unknown column channel");
    expect(info.title).toBe("This data can't answer that");
    expect(info.hint).toBe("Query references unknown column channel");
    expect(info.next).toBe("rephrase");
  });

  it("labels a failure by what it needs, keeping red for faults worth retrying", () => {
    expect(failureLook("setup_required: no eligible model")).toEqual({ label: "Needs setup", tone: "warn" });
    expect(failureLook("Run budget exhausted: cost ceiling reached")).toEqual({ label: "Over the limit", tone: "warn" });
    expect(failureLook("Query references unknown column channel")).toEqual({ label: "Not answered", tone: "neutral" });
    expect(failureLook("Provider call timed out after 60s")).toEqual({ label: "Failed", tone: "err" });
  });

  it("leaves a partial-answer note as it is, with no action", () => {
    expect(friendlyError("2 steps failed, so the answer may be partial.")).toEqual({
      title: "2 steps failed, so the answer may be partial.",
      hint: null,
      next: null,
      showRaw: false,
    });
  });

  it("names a progress step in plain words", () => {
    expect(stepLabel("t1_analyze", "add up paid orders in October.")).toBe("Add up paid orders in October");
    expect(stepLabel("t2_reconcile", null)).toBe("Cross-checking the figures");
    expect(stepLabel("check", null)).toBe("Checking the answer against the data");
    expect(stepLabel("t3_custom_step", null)).toBe("Custom step");
  });
});
