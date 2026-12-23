import { describe, expect, it } from "vitest";
import { evenRows, fillRows, move, nudge, resize, rowsFor, sameArrangement, settle, withHeights, type Placed } from "@/features/dashboard/grid";

const card = (id: string, x: number, y: number, w: number, h: number): Placed => ({ id, x, y, w, h });
const at = (cards: Placed[]) => Object.fromEntries(cards.map((c) => [c.id, [c.x, c.y, c.w, c.h]]));
const find = (cards: Placed[], id: string) => cards.find((c) => c.id === id)!;

const TILES = [card("a", 0, 0, 4, 4), card("b", 4, 0, 4, 4), card("c", 8, 0, 4, 4), card("wide", 0, 4, 12, 6)];

const noOverlap = (cards: Placed[]) =>
  cards.every((a, i) => cards.slice(i + 1).every((b) => a.x >= b.x + b.w || b.x >= a.x + a.w || a.y >= b.y + b.h || b.y >= a.y + a.h));

describe("settle", () => {
  it("closes empty rows and never overlaps cards", () => {
    const cards = settle([card("a", 0, 3, 6, 2), card("b", 0, 9, 12, 2), card("c", 4, 4, 4, 5)]);
    expect(at(cards)).toEqual({ a: [0, 0, 6, 2], c: [4, 2, 4, 5], b: [0, 7, 12, 2] });
    expect(noOverlap(cards)).toBe(true);
    expect(sameArrangement(settle(cards), cards)).toBe(true);
  });
});

describe("move", () => {
  it("trades places inside a full row once the middle of the neighbour is passed", () => {
    const a = find(TILES, "a");
    expect(sameArrangement(move(TILES, a, { x: 1.9, y: 0 }, 12), TILES)).toBe(true);
    expect(at(move(TILES, a, { x: 2.1, y: 0.4 }, 12))).toMatchObject({ b: [0, 0, 4, 4], a: [4, 0, 4, 4], c: [8, 0, 4, 4], wide: [0, 4, 12, 6] });
    expect(at(move(TILES, a, { x: 7, y: -0.6 }, 12))).toMatchObject({ b: [0, 0, 4, 4], c: [4, 0, 4, 4], a: [8, 0, 4, 4] });
    expect(at(move(TILES, find(TILES, "c"), { x: 5, y: 0 }, 12))).toMatchObject({ a: [0, 0, 4, 4], c: [4, 0, 4, 4], b: [8, 0, 4, 4] });
  });

  it("moves freely where the row has room", () => {
    const cards = [card("a", 0, 0, 3, 2), card("b", 9, 0, 3, 2)];
    expect(at(move(cards, cards[0], { x: 3.6, y: 0 }, 12))).toEqual({ a: [4, 0, 3, 2], b: [9, 0, 3, 2] });
    expect(at(move(cards, cards[0], { x: 7.4, y: 0 }, 12))).toEqual({ a: [6, 0, 3, 2], b: [9, 0, 3, 2] });
  });

  it("goes under a card when its bottom edge passes the middle, and back when its top edge does", () => {
    const a = find(TILES, "a");
    expect(find(move(TILES, a, { x: 0, y: 2.9 }, 12), "a").y).toBe(0);
    const below = move(TILES, a, { x: 0, y: 3.1 }, 12);
    expect(at(below)).toMatchObject({ wide: [0, 4, 12, 6], a: [0, 10, 4, 4] });
    expect(find(move(below, find(below, "a"), { x: 0, y: 7.1 }, 12), "a").y).toBe(10);
    expect(at(move(below, find(below, "a"), { x: 0, y: 6.9 }, 12))).toEqual(at(TILES));
  });

  it("takes a card from another section where it is held", () => {
    const incoming = card("new", 0, 0, 6, 3);
    const first = move(TILES, incoming, { x: 0.2, y: 0.5 }, 12);
    expect(at(first)).toMatchObject({ new: [0, 0, 6, 3], a: [0, 3, 4, 4], b: [4, 3, 4, 4], c: [8, 0, 4, 4] });
    expect(find(move(TILES, incoming, { x: 6, y: 40 }, 12), "new")).toMatchObject({ x: 6, y: 10 });
    expect(find(move([], incoming, { x: 9, y: 2 }, 12), "new")).toMatchObject({ x: 6, y: 0 });
    expect(noOverlap(first)).toBe(true);
  });

  it("reorders a single column", () => {
    const column = [card("a", 0, 0, 1, 4), card("b", 0, 4, 1, 2), card("c", 0, 6, 1, 4)];
    expect(at(move(column, column[0], { x: 0, y: 1.2 }, 1))).toEqual({ b: [0, 0, 1, 2], a: [0, 2, 1, 4], c: [0, 6, 1, 4] });
    expect(at(move(column, column[2], { x: 0, y: 1.5 }, 1))).toEqual({ c: [0, 0, 1, 4], a: [0, 4, 1, 4], b: [0, 8, 1, 2] });
  });
});

describe("nudge", () => {
  it("steps a column, trades places, and stops at the edge", () => {
    const loose = [card("a", 0, 0, 3, 2)];
    expect(at(nudge(loose, "a", "right", 12)!)).toEqual({ a: [1, 0, 3, 2] });
    expect(nudge(loose, "a", "left", 12)).toBeNull();
    expect(nudge(loose, "a", "down", 12)).toBeNull();
    expect(at(nudge(TILES, "a", "right", 12)!)).toMatchObject({ b: [0, 0, 4, 4], a: [4, 0, 4, 4] });
  });

  it("passes the next card up or down, and back again", () => {
    const down = nudge(TILES, "b", "down", 12)!;
    expect(at(down)).toMatchObject({ wide: [0, 4, 12, 6], b: [4, 10, 4, 4] });
    expect(at(nudge(down, "b", "up", 12)!)).toEqual(at(TILES));
    expect(at(nudge(TILES, "wide", "up", 12)!)).toMatchObject({ wide: [0, 0, 12, 6], a: [0, 6, 4, 4] });
  });
});

describe("resize", () => {
  const smallest = { w: 2, h: 2 };

  it("pushes neighbours down and keeps to the smallest size and the grid", () => {
    expect(at(resize(TILES, "a", { w: 6, h: 4 }, smallest, 12))).toMatchObject({ a: [0, 0, 6, 4], b: [4, 4, 4, 4], c: [8, 0, 4, 4], wide: [0, 8, 12, 6] });
    expect(find(resize(TILES, "a", { w: 0, h: 0 }, smallest, 12), "a")).toMatchObject(smallest);
    expect(find(resize(TILES, "c", { w: 9, h: 4 }, smallest, 12), "c")).toMatchObject({ x: 8, w: 4 });
  });
});

describe("any sequence of edits", () => {
  it("keeps every card inside the grid and clear of the others", () => {
    let seed = 7;
    const random = (below: number) => (seed = (seed * 48271) % 2147483647) % below;
    for (let round = 0; round < 60; round++) {
      const columns = [12, 6, 1][random(3)];
      const cards = Array.from({ length: 2 + random(9) }, (_, i) => {
        const w = Math.min(columns, 1 + random(columns));
        return card(`c${i}`, random(columns - w + 1), random(12), w, 1 + random(5));
      });
      let arranged = settle(cards);
      for (let edit = 0; edit < 25; edit++) {
        const picked = arranged[random(arranged.length)];
        const target = { x: random(columns * 10) / 10 - 1, y: random(200) / 10 - 2 };
        const next = [
          () => move(arranged, picked, target, columns),
          () => resize(arranged, picked.id, { w: random(14), h: random(9) }, { w: 1, h: 1 }, columns),
          () => nudge(arranged, picked.id, (["left", "right", "up", "down"] as const)[random(4)], columns) ?? arranged,
        ][random(3)]();
        expect(next.map((c) => c.id).sort()).toEqual(arranged.map((c) => c.id).sort());
        expect(noOverlap(next)).toBe(true);
        expect(next.every((c) => c.x >= 0 && c.y >= 0 && c.w >= 1 && c.x + c.w <= columns)).toBe(true);
        expect(sameArrangement(settle(next), next)).toBe(true);
        arranged = next;
      }
    }
  });
});

describe("automatic rows", () => {
  it("spreads cards evenly over rows", () => {
    expect(evenRows(5, 4)).toEqual([3, 2]);
    expect(evenRows(4, 4)).toEqual([4]);
    expect(evenRows(7, 3)).toEqual([3, 2, 2]);
    expect(evenRows(0, 3)).toEqual([]);
  });

  it("fills rows from the left and stretches the last card", () => {
    const rows = fillRows([{ id: "a", w: 4 }, { id: "b", w: 4 }, { id: "c", w: 6 }, { id: "d", w: 12 }, { id: "e", w: 3 }], 12);
    expect(at(rows)).toEqual({ a: [0, 0, 4, 1], b: [4, 0, 8, 1], c: [0, 1, 12, 1], d: [0, 2, 12, 1], e: [0, 3, 12, 1] });
  });

  it("gives every card of a row the height of the tallest", () => {
    const rows = fillRows([{ id: "a", w: 6 }, { id: "b", w: 6 }, { id: "c", w: 12 }], 12);
    const heights: Record<string, number> = { a: 3, b: 5, c: 4 };
    expect(at(withHeights(rows, (id) => heights[id], 2))).toEqual({ a: [0, 2, 6, 5], b: [6, 2, 6, 5], c: [0, 7, 12, 4] });
  });

  it("counts the rows a height needs, gaps included", () => {
    expect(rowsFor(64)).toBe(1);
    expect(rowsFor(65)).toBe(2);
    expect(rowsFor(140)).toBe(2);
  });
});
