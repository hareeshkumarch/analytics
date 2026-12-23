import { describe, expect, it } from "vitest";
import { cardPath, mergePins } from "@/lib/api/dashboards";
import type { PinOut } from "@/lib/api/types";

const pin = (pin_id: string, title: string) => ({ pin_id, title }) as PinOut;

describe("mergePins", () => {
  it("replaces the cards that changed, drops removed ones and keeps the order and the rest", () => {
    const list = { pins: [pin("a", "A"), pin("b", "B"), pin("c", "C")] };
    const merged = mergePins(list, [pin("c", "C2"), pin("a", "A2")], ["b"]);
    expect(merged.pins.map((p) => `${p.pin_id}:${p.title}`)).toEqual(["a:A2", "c:C2"]);
    expect(list.pins.map((p) => p.title)).toEqual(["A", "B", "C"]);
  });
});

describe("cardPath", () => {
  it("points at one card's field, escaped as RFC 6901 asks", () => {
    expect(cardPath("pin_a", "chart")).toBe("/cards/pin_a/chart");
    expect(cardPath("a/b~c", "title")).toBe("/cards/a~1b~0c/title");
  });
});
