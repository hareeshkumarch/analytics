import { describe, expect, it } from "vitest";
import { friendlyError } from "./askTypes";

describe("friendlyError", () => {
  it("sends setup problems to the page that fixes them, without a retry", () => {
    expect(friendlyError("setup_required: no eligible model").next).toBe("settings");
    expect(friendlyError("Run budget exhausted: cost ceiling reached").next).toBe("settings");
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

  it("shows a message it doesn't recognise in the server's own words", () => {
    const info = friendlyError("Query references unknown column channel");
    expect(info.title).toBe("This question couldn't be answered");
    expect(info.hint).toBe("Query references unknown column channel");
  });

  it("leaves a partial-answer note as it is, with no action", () => {
    expect(friendlyError("2 steps failed, so the answer may be partial.")).toEqual({
      title: "2 steps failed, so the answer may be partial.",
      hint: null,
      next: null,
      showRaw: false,
    });
  });
});
