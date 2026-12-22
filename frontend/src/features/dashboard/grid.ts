export type Place = { x: number; y: number; w: number; h: number };

export interface Placed extends Place {
  id: string;
}

export type Size = Pick<Place, "w" | "h">;
export type Direction = "left" | "right" | "up" | "down";

export const ROW_PX = 64;
export const GAP_PX = 12;
export const MAX_ROWS = 60;

const STEPS: Record<Direction, [number, number]> = { left: [-1, 0], right: [1, 0], up: [0, -1], down: [0, 1] };

const clamp = (value: number, low: number, high: number) => Math.min(Math.max(value, low), high);
const right = (place: Place) => place.x + place.w;
const bottom = (place: Place) => place.y + place.h;
const middleColumn = (place: Place) => place.x + place.w / 2;
const middleRow = (place: Place) => place.y + place.h / 2;
const sharesColumns = (a: Place, b: Place) => a.x < right(b) && b.x < right(a);
const sharesRows = (a: Place, b: Place) => a.y < bottom(b) && b.y < bottom(a);

export const byPosition = (a: Place, b: Place) => a.y - b.y || a.x - b.x;
export const endOf = (places: Place[]) => Math.max(0, ...places.map(bottom));
export const rowsFor = (px: number) => clamp(Math.ceil((px + GAP_PX) / (ROW_PX + GAP_PX)), 1, MAX_ROWS);

/** Cards rise, in the order given, until they meet one above them: a dashboard never keeps empty rows. */
function stack(cards: Placed[]): Placed[] {
  const placed: Placed[] = [];
  for (const card of cards) placed.push({ ...card, y: endOf(placed.filter((above) => sharesColumns(above, card))) });
  return placed.sort(byPosition);
}

export const settle = (cards: Placed[]) => stack([...cards].sort(byPosition));

export function sameArrangement(a: Placed[], b: Placed[]): boolean {
  const before = new Map(b.map((card) => [card.id, card]));
  return a.length === b.length && a.every((card) => (["x", "y", "w", "h"] as const).every((key) => before.get(card.id)?.[key] === card[key]));
}

/** Within its row a card trades places with the neighbours it has passed, so a full row stays a full row. */
function slide(others: Placed[], card: Placed, x: number, columns: number): Placed[] {
  const beside = new Set(others.filter((other) => sharesRows(other, card)));
  const onRight = (other: Placed) => other.x >= right(card);
  const passed = (other: Placed) => beside.has(other) && (onRight(other) ? x + card.w > middleColumn(other) : x < middleColumn(other));
  const next = others.map((other) => (passed(other) ? { ...other, x: other.x + (onRight(other) ? -card.w : card.w) } : other));
  const nowLeft = next.filter((_, i) => beside.has(others[i]) && onRight(others[i]) === passed(others[i]));
  const nowRight = next.filter((_, i) => beside.has(others[i]) && onRight(others[i]) !== passed(others[i]));
  const low = Math.max(0, ...nowLeft.map(right));
  const high = Math.min(columns, ...nowRight.map((other) => other.x));
  if (high - low < card.w) return [...others, card];
  return [...next, { ...card, x: clamp(Math.round(x), low, high - card.w) }];
}

/** `cards` are the places before the move, so the result depends only on where the card is held, not on how it got there. */
export function move(cards: Placed[], card: Placed, target: Pick<Place, "x" | "y">, columns: number): Placed[] {
  const origin = cards.find((other) => other.id === card.id);
  const others = cards.filter((other) => other !== origin).sort(byPosition);
  if (origin && Math.abs(target.y - origin.y) <= 1) return settle(slide(others, origin, target.x, columns));
  const held = { ...card, x: clamp(Math.round(target.x), 0, columns - card.w) };
  // The edge that leads the way has to pass a card's middle: the bottom edge going down, the top edge going up.
  const passed = (other: Placed) => target.y + (origin && other.y >= bottom(origin) ? card.h : 0) > middleRow(other);
  const ahead = others.findIndex((other) => sharesColumns(other, held) && !passed(other));
  const at = ahead === -1 ? others.length : ahead;
  return stack([...others.slice(0, at), held, ...others.slice(at)]);
}

export function nudge(cards: Placed[], id: string, direction: Direction, columns: number): Placed[] | null {
  const card = cards.find((other) => other.id === id);
  if (!card) return null;
  const [dx, dy] = STEPS[direction];
  for (let step = 1; step <= Math.max(columns, endOf(cards) + 2); step++) {
    const next = move(cards, card, { x: card.x + dx * step, y: card.y + dy * step }, columns);
    if (!sameArrangement(next, cards)) return next;
  }
  return null;
}

export function resize(cards: Placed[], id: string, size: Size, smallest: Size, columns: number): Placed[] {
  return settle(
    cards.map((card) =>
      card.id === id
        ? { ...card, w: clamp(Math.round(size.w), smallest.w, columns - card.x), h: clamp(Math.round(size.h), smallest.h, MAX_ROWS) }
        : card,
    ),
  );
}

export function evenRows(count: number, perRow: number): number[] {
  const rows = Math.ceil(count / perRow);
  return Array.from({ length: rows }, (_, i) => Math.floor(count / rows) + (i < count % rows ? 1 : 0));
}

export function fillRows(cards: { id: string; w: number }[], columns: number): Placed[] {
  const placed: Placed[] = [];
  for (const { id, w } of cards) {
    const last = placed[placed.length - 1];
    const fits = last && right(last) + w <= columns;
    if (last && !fits) last.w = columns - last.x;
    placed.push({ id, x: fits ? right(last) : 0, y: last ? last.y + (fits ? 0 : 1) : 0, w: Math.min(w, columns), h: 1 });
  }
  const last = placed[placed.length - 1];
  if (last) last.w = columns - last.x;
  return placed;
}

export function withHeights(rows: Placed[], heightOf: (id: string) => number, top = 0): Placed[] {
  const heights: number[] = [];
  for (const card of rows) heights[card.y] = Math.max(heights[card.y] ?? 0, heightOf(card.id));
  const tops = heights.map((_, i) => top + heights.slice(0, i).reduce((sum, h) => sum + h, 0));
  return rows.map((card) => ({ ...card, y: tops[card.y], h: heights[card.y] }));
}
