"use client";

import { useEffect, useRef, useState } from "react";
import { GAP_PX, ROW_PX } from "@/features/dashboard/grid";

export type DragMode = "move" | "resize";

export interface Drag {
  mode: DragMode;
  id: string;
  from: string;
  over: string;
  target: { x: number; y: number };
  drawn: { left: number; top: number; width: number; height: number };
}

const STARTS_AFTER_PX = 4;
const SCROLL_EDGE_PX = 96;

export function useCardDrag(columnPitch: number, onDrop: (drag: Drag) => void) {
  const [drag, setDrag] = useState<Drag | null>(null);
  const grids = useRef(new Map<string, HTMLElement | null>());
  const abandon = useRef<(() => void) | null>(null);
  const drop = useRef(onDrop);

  useEffect(() => {
    drop.current = onDrop;
  });
  useEffect(() => () => abandon.current?.(), []);

  function begin(e: React.PointerEvent<HTMLElement>, id: string, from: string, mode: DragMode) {
    const card = e.currentTarget.closest<HTMLElement>("[data-card]");
    if (e.button !== 0 || !card || abandon.current) return;
    const { pointerId } = e;
    const start = card.getBoundingClientRect();
    const grabbed = { x: e.clientX, y: e.clientY, scroll: window.scrollY };
    let pointer = { x: e.clientX, y: e.clientY };
    let held: Drag | null = null;
    let frame = 0;

    const follow = () => {
      const dx = pointer.x - grabbed.x;
      const dy = pointer.y - grabbed.y;
      const home = grids.current.get(from)?.getBoundingClientRect();
      if (!home || (!held && Math.hypot(dx, dy) < STARTS_AFTER_PX)) return;
      const corner = { left: start.left + dx, top: start.top + dy };
      const drawn = { left: corner.left - home.left, top: corner.top - home.top, width: start.width, height: start.height };
      if (mode === "resize") {
        const height = start.height + dy + window.scrollY - grabbed.scroll;
        const target = { x: (start.width + dx + GAP_PX) / columnPitch, y: (height + GAP_PX) / (ROW_PX + GAP_PX) };
        held = { mode, id, from, over: from, target, drawn };
      } else {
        const away = (rect: DOMRect) => Math.max(rect.top - pointer.y, pointer.y - rect.bottom, 0);
        const sections = [...grids.current].flatMap(([section, el]) => (el ? [{ section, rect: el.getBoundingClientRect() }] : []));
        const nearest = sections.reduce((best, next) => (away(next.rect) < away(best.rect) ? next : best));
        const target = { x: (corner.left - nearest.rect.left) / columnPitch, y: (corner.top - nearest.rect.top) / (ROW_PX + GAP_PX) };
        held = { mode, id, from, over: nearest.section, target, drawn };
      }
      setDrag(held);
    };

    const onMove = (event: PointerEvent) => {
      if (event.pointerId !== pointerId) return;
      pointer = { x: event.clientX, y: event.clientY };
      follow();
    };
    const finish = (dropped: boolean) => {
      window.cancelAnimationFrame(frame);
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("scroll", follow);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onCancel);
      window.removeEventListener("blur", onCancel);
      window.removeEventListener("keydown", onKey, true);
      abandon.current = null;
      setDrag(null);
      if (dropped && held) drop.current(held);
    };
    const onUp = (event: PointerEvent) => event.pointerId === pointerId && finish(true);
    const onCancel = () => finish(false);
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      event.preventDefault();
      event.stopPropagation();
      finish(false);
    };
    const scrollNearEdges = () => {
      const past = Math.min(pointer.y - SCROLL_EDGE_PX, 0) + Math.max(pointer.y - (window.innerHeight - SCROLL_EDGE_PX), 0);
      const end = Math.max(...[...grids.current.values()].map((el) => el?.getBoundingClientRect().bottom ?? 0));
      const more = past < 0 || end > window.innerHeight - SCROLL_EDGE_PX;
      if (held && past && more) window.scrollBy(0, Math.max(-SCROLL_EDGE_PX, Math.min(SCROLL_EDGE_PX, past)) / 6);
      frame = window.requestAnimationFrame(scrollNearEdges);
    };

    window.addEventListener("pointermove", onMove);
    window.addEventListener("scroll", follow, { passive: true });
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onCancel);
    window.addEventListener("blur", onCancel);
    window.addEventListener("keydown", onKey, true);
    frame = window.requestAnimationFrame(scrollNearEdges);
    abandon.current = onCancel;
  }

  const gridRef = (sectionId: string) => (el: HTMLElement | null) => {
    grids.current.set(sectionId, el);
  };

  return { drag, begin, gridRef };
}
