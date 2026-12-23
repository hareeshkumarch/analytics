import { describe, expect, it } from "vitest";
import { applyEdit, beginDraft, hasChanges, redo, undo, type Edit } from "@/features/dashboard/draft";
import { layoutOf, removeItem } from "@/features/dashboard/layout";

const start = beginDraft(3, layoutOf(null, ["p1", "p2"]));
const without = (edit: Edit, id: string): Edit => ({ layout: removeItem(edit.layout, id), removed: [...edit.removed, id] });

describe("draft", () => {
  it("starts unchanged and steps back and forth through edits", () => {
    expect(hasChanges(start)).toBe(false);
    expect(undo(start)).toBe(start);
    const one = applyEdit(start, without(start.present, "p1"));
    const two = applyEdit(one, without(one.present, "p2"));
    expect(two.present.removed).toEqual(["p1", "p2"]);
    const back = undo(undo(two));
    expect(back.present).toEqual(start.present);
    expect(hasChanges(back)).toBe(false);
    expect(redo(back).present).toEqual(one.present);
    expect(redo(redo(back)).present).toEqual(two.present);
    expect(redo(two)).toBe(two);
  });

  it("forgets undone steps once something else is changed", () => {
    const one = applyEdit(start, without(start.present, "p1"));
    const other = applyEdit(undo(one), without(start.present, "p2"));
    expect(redo(other)).toBe(other);
    expect(other.present.removed).toEqual(["p2"]);
    expect(other.version).toBe(3);
  });
});
