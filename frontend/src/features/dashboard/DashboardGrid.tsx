"use client";

import React, { useId, useLayoutEffect, useRef, useState } from "react";
import type { PinOut } from "@/lib/api/types";
import { HScroll } from "@/components/HScroll";
import { Icon } from "@/components/Icon";
import { RuleLabel } from "@/components/Rule";
import { SafeMarkdown } from "@/components/SafeMarkdown";
import { cardCls, coarseTallCls, cx } from "@/components/ui";
import { cardKind } from "@/features/dashboard/cards";
import { GAP_PX, ROW_PX, byPosition, endOf } from "@/features/dashboard/grid";
import { COLUMNS, arrange, breakpointFor, type CardKind, type Item, type Section, type Tab } from "@/features/dashboard/layout";

export type Pins = ReadonlyMap<string, PinOut>;

export interface CardLook {
  compact: boolean;
  fill: boolean;
  heading: "h2" | "h3";
}

const COMPACT_PX = 420;

export const pinOf = (pins: Pins, item: Item): PinOut | undefined => (item.pin_id ? pins.get(item.pin_id) : undefined);

export const kindIn =
  (pins: Pins) =>
  (item: Item): CardKind => {
    if (item.kind === "text") return "text";
    const pin = pinOf(pins, item);
    return pin ? cardKind(pin) : "figure";
  };

export const isCompact = (kind: CardKind, width: number): boolean => kind === "figure" || width < COMPACT_PX;

export function useElementWidth<T extends HTMLElement>() {
  const [element, ref] = useState<T | null>(null);
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => {
    if (!element) return;
    const measure = () => setWidth(element.clientWidth);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, [element]);
  return { ref, width };
}

export function TextCard({ text }: { text: string }) {
  return (
    <div className={cx(cardCls, "h-full w-full min-w-0 p-5")}>
      <span aria-hidden="true" className="float-right hidden h-6 w-14 group-data-[editing]/card:block" />
      <SafeMarkdown content={text} />
    </div>
  );
}

export function CardGrid({
  items,
  pins,
  width,
  label,
  heading,
  renderPin,
}: {
  items: Item[];
  pins: Pins;
  width: number;
  label: string;
  heading: CardLook["heading"];
  renderPin: (pin: PinOut, look: CardLook) => React.ReactNode;
}) {
  const breakpoint = breakpointFor(width);
  const columns = COLUMNS[breakpoint];
  const kindOf = kindIn(pins);
  const { places, auto } = arrange(items, breakpoint, kindOf, width);
  const byId = new Map(items.map((item) => [item.item_id, item]));
  return (
    <ul
      aria-label={label}
      className="grid"
      style={{
        gap: GAP_PX,
        gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))`,
        gridTemplateRows: auto ? undefined : `repeat(${endOf(places)}, minmax(${ROW_PX}px, auto))`,
      }}
    >
      {[...places].sort(byPosition).map((place, index) => {
        const item = byId.get(place.id)!;
        const pin = pinOf(pins, item);
        return (
          <li
            key={place.id}
            className="flex min-w-0 animate-fade-up"
            style={{
              gridColumn: `${place.x + 1} / span ${place.w}`,
              gridRow: `${place.y + 1} / span ${place.h}`,
              // Cards arrive a beat apart, capped so a long list never keeps the last ones waiting.
              animationDelay: `${Math.min(index, 5) * 45}ms`,
            }}
          >
            {pin ? renderPin(pin, { compact: isCompact(kindOf(item), (width * place.w) / columns), fill: !auto, heading }) : <TextCard text={item.text ?? ""} />}
          </li>
        );
      })}
    </ul>
  );
}

export function DashboardSection({
  section,
  ...grid
}: {
  section: Section;
  pins: Pins;
  width: number;
  renderPin: (pin: PinOut, look: CardLook) => React.ReactNode;
}) {
  const [open, setOpen] = useState(!section.collapsed);
  const titleId = useId();
  if (!section.title) {
    return section.items.length > 0 ? <CardGrid items={section.items} label="Pinned answers" heading="h2" {...grid} /> : null;
  }
  return (
    <section aria-labelledby={titleId} className="space-y-3">
      <div className="flex items-center gap-3">
        <h2 id={titleId} className="min-w-0">
          <button
            type="button"
            aria-expanded={open}
            onClick={() => setOpen((now) => !now)}
            className={cx("group inline-flex min-h-[32px] max-w-full items-center gap-2 rounded-sm text-left", coarseTallCls)}
          >
            <RuleLabel className="min-w-0 transition-colors group-hover:text-ink">{section.title}</RuleLabel>
            <Icon name="chevron-down" className={cx("h-3.5 w-3.5 shrink-0 text-secondary transition-transform", open && "rotate-180")} />
          </button>
        </h2>
        <span aria-hidden="true" className="h-px min-w-6 flex-1 bg-border" />
      </div>
      {open &&
        (section.items.length > 0 ? (
          <CardGrid items={section.items} label={section.title} heading="h3" {...grid} />
        ) : (
          <p className="text-sm text-secondary">No cards in this section yet.</p>
        ))}
    </section>
  );
}

export const tabPanelId = (tabId: string) => `dashboard-panel-${tabId}`;
const tabButtonId = (tabId: string) => `dashboard-tab-${tabId}`;

export function DashboardTabs({ tabs, open, onOpen }: { tabs: Tab[]; open: string; onOpen: (tabId: string) => void }) {
  const buttons = useRef(new Map<string, HTMLButtonElement | null>());

  function onKey(e: React.KeyboardEvent, at: number) {
    const next = { ArrowRight: at + 1, ArrowLeft: at - 1, Home: 0, End: tabs.length - 1 }[e.key];
    if (next === undefined) return;
    e.preventDefault();
    const tab = tabs[(next + tabs.length) % tabs.length];
    onOpen(tab.tab_id);
    buttons.current.get(tab.tab_id)?.focus();
  }

  return (
    <HScroll label="Tabs of this dashboard" fadeFrom="from-canvas">
      <div role="tablist" aria-label="Tabs of this dashboard" className="flex w-max min-w-full border-b border-border">
        {tabs.map((tab, at) => {
          const active = tab.tab_id === open;
          return (
            <button
              key={tab.tab_id}
              ref={(el) => {
                buttons.current.set(tab.tab_id, el);
              }}
              type="button"
              role="tab"
              id={tabButtonId(tab.tab_id)}
              aria-selected={active}
              aria-controls={active ? tabPanelId(tab.tab_id) : undefined}
              tabIndex={active ? 0 : -1}
              onClick={() => onOpen(tab.tab_id)}
              onKeyDown={(e) => onKey(e, at)}
              className={cx(
                "-mb-px inline-flex min-h-[40px] items-center whitespace-nowrap border-b-2 px-3.5 text-sm transition-colors",
                coarseTallCls,
                active ? "border-accent font-medium text-ink" : "border-transparent text-secondary hover:text-ink",
              )}
            >
              {tab.name}
            </button>
          );
        })}
      </div>
    </HScroll>
  );
}

export function TabPanel({ tabs, open, children }: { tabs: Tab[]; open: string; children: React.ReactNode }) {
  if (tabs.length < 2) return <div className="space-y-6">{children}</div>;
  return (
    <div role="tabpanel" id={tabPanelId(open)} aria-labelledby={tabButtonId(open)} className="space-y-6">
      {children}
    </div>
  );
}
