"use client";

import { words } from "@/lib/scan";
import React, { useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from "react";
import { ApiError, apiFetch, errorMessage, newId } from "@/lib/api/client";
import { dashboardPath, useReloadDashboards } from "@/lib/api/dashboards";
import type { DashboardOut, SaveLayoutRequest } from "@/lib/api/types";
import { scrollBehavior } from "@/lib/motion";
import { excerptMarkdown } from "@/lib/text";
import { toast } from "@/lib/toast";
import { useWorkspace } from "@/lib/workspace";
import { ActionMenu, type MenuAction } from "@/components/ActionMenu";
import { Icon } from "@/components/Icon";
import { Notice, Segmented, Spinner, btn, cx, dangerConfirmBtnCls, iconBtnLgCls, inputCls, textBtnLgCls } from "@/components/ui";
import { TextCardDialog } from "@/features/dashboard/DashboardDialogs";
import { DashboardTabs, TabPanel, isCompact, kindIn, pinOf, type Pins } from "@/features/dashboard/DashboardGrid";
import { EditCard, gripId, type Box } from "@/features/dashboard/EditCard";
import { applyEdit, hasChanges, redo, undo, useDraftStore, type Draft } from "@/features/dashboard/draft";
import { GAP_PX, ROW_PX, byPosition, endOf, nudge, resize, sameArrangement, type Direction, type Place, type Placed, type Size } from "@/features/dashboard/grid";
import {
  BREAKPOINTS,
  COLUMNS,
  addItem,
  addSection,
  addTab,
  arrange,
  arrangedAt,
  breakpointFor,
  carry,
  editItemText,
  editSection,
  forgetPlaces,
  inGridRows,
  itemsOf,
  moveItem,
  putPlaces,
  removeItem,
  removeSection,
  removeTab,
  renameTab,
  shiftSection,
  shiftTab,
  smallestFor,
  usualRows,
  whereabouts,
  withCards,
  type Breakpoint,
  type Item,
  type Layout,
  type Section,
} from "@/features/dashboard/layout";
import { useCardDrag, type Drag } from "@/features/dashboard/useCardDrag";

const MAX_TABS = 12;
const MAX_SECTIONS_ON_TAB = 60;
const MAX_ITEMS = 200;
const EMPTY_SECTION_ROWS = 2;

const SIZE_NAMES: Record<Breakpoint, { label: string; many: string }> = {
  lg: { label: "Desktop", many: "Desktops" },
  md: { label: "Tablet", many: "Tablets" },
  sm: { label: "Phone", many: "Phones" },
};
const PREVIEW_PX = { lg: Infinity, md: 720, sm: 390 };

const ARROW_KEYS: Record<string, Direction> = { ArrowLeft: "left", ArrowRight: "right", ArrowUp: "up", ArrowDown: "down" };
const GROWTH: Record<Direction, { by: Size; word: string }> = {
  left: { by: { w: -1, h: 0 }, word: "narrower" },
  right: { by: { w: 1, h: 0 }, word: "wider" },
  up: { by: { w: 0, h: -1 }, word: "shorter" },
  down: { by: { w: 0, h: 1 }, word: "taller" },
};

const capital = (word: string) => word[0].toUpperCase() + word.slice(1);

interface OpenSection extends Section {
  auto: boolean;
  places: Placed[];
}

const nameOf = (section: Pick<Section, "title">, at: number) => (section.title ? `“${section.title}”` : `section ${at + 1}`);

function InlineName({
  id,
  value,
  label,
  placeholder,
  maxLength,
  required = false,
  onChange,
}: {
  id: string;
  value: string;
  label: string;
  placeholder: string;
  maxLength: number;
  required?: boolean;
  onChange: (value: string) => void;
}) {
  const [text, setText] = useState(value);
  useEffect(() => setText(value), [value]);
  const keep = () => {
    const clean = words(text).join(" ");
    if (clean === value || (required && !clean)) setText(value);
    else onChange(clean);
  };
  return (
    <input
      id={id}
      aria-label={label}
      value={text}
      placeholder={placeholder}
      maxLength={maxLength}
      onChange={(e) => setText(e.target.value)}
      onBlur={keep}
      onKeyDown={(e) => {
        if (e.key === "Enter") keep();
        if (e.key === "Escape") setText(value);
      }}
      className={cx(inputCls, "min-w-0 max-w-sm flex-1")}
    />
  );
}

function StepButton({ label, icon, ...button }: { label: string; icon: "undo" | "redo" | "arrow-up" | "arrow-down" | "arrow-left" | "arrow-right" } & React.ComponentProps<"button">) {
  return (
    <button type="button" aria-label={label} title={label} className={iconBtnLgCls} {...button}>
      <Icon name={icon} />
    </button>
  );
}

export function DashboardEditor({
  dashboard,
  draft,
  pins,
  width,
  tabId,
  onTab,
}: {
  dashboard: DashboardOut;
  draft: Draft;
  pins: Pins;
  width: number;
  tabId: string;
  onTab: (tabId: string) => void;
}) {
  const ws = useWorkspace();
  const reload = useReloadDashboards();
  const setDraft = useDraftStore((s) => s.setDraft);
  const base = useId();
  const [chosenSize, setChosenSize] = useState<Breakpoint | null>(null);
  const [measured, setMeasured] = useState<Record<string, number>>({});
  const [said, setSaid] = useState("");
  const [discarding, setDiscarding] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [conflict, setConflict] = useState(false);
  const [note, setNote] = useState<{ itemId: string | null; text: string } | null>(null);
  const focusNext = useRef<string | null>(null);
  const say = (text: string) => setSaid(capital(text));

  const own = breakpointFor(width);
  const sizes = BREAKPOINTS.slice(BREAKPOINTS.indexOf(own));
  const size = chosenSize && sizes.includes(chosenSize) ? chosenSize : own;
  const columns = COLUMNS[size];
  const canvasWidth = size === own ? width : Math.min(width, PREVIEW_PX[size]);
  const pitch = { x: (canvasWidth + GAP_PX) / columns, y: ROW_PX + GAP_PX };

  const { removed } = draft.present;
  const layout = useMemo(
    () => withCards(draft.present.layout, [...pins.keys()].filter((id) => !removed.includes(id))),
    [draft.present.layout, removed, pins],
  );
  const tab = layout.tabs.find((t) => t.tab_id === tabId) ?? layout.tabs[0];
  const tabAt = layout.tabs.indexOf(tab);
  const kindOf = kindIn(pins);
  const sections: OpenSection[] = tab.sections.map((section) => {
    const items = section.items.filter((item) => item.kind === "text" || pins.has(item.pin_id ?? ""));
    const kinds = new Map(items.map((item) => [item.item_id, kindOf(item)]));
    const arrangement = arrange(items, size, kindOf, canvasWidth);
    return { ...section, items, auto: arrangement.auto, places: inGridRows(arrangement, (id) => measured[id] ?? usualRows(kinds.get(id)!)) };
  });
  const placesNow = new Map(sections.map((section) => [section.section_id, section.places]));
  const itemById = new Map(itemsOf(layout).map((item) => [item.item_id, item]));
  const labelOf = (item: Item) => pinOf(pins, item)?.title ?? `text “${excerptMarkdown(item.text?.trim().split("\n")[0], 40)}”`;
  const smallest = (item: Item): Size => {
    const { w, h } = smallestFor(kindOf(item), size);
    return { w, h: Math.max(h, measured[item.item_id] ?? 0) };
  };

  const measure = useCallback(
    (itemId: string, rows: number) => setMeasured((now) => (now[itemId] === rows ? now : { ...now, [itemId]: rows })),
    [],
  );

  const setPresent = (next: Draft | undefined) => setDraft(dashboard.dashboard_id, next);
  function edit(change: (layout: Layout) => Layout, takenOff?: string) {
    setError(null);
    setPresent(applyEdit(draft, { layout: change(layout), removed: takenOff ? [...removed, takenOff] : removed }));
  }

  function put(id: string, from: OpenSection, to: OpenSection, next: ReadonlyMap<string, Placed[]>, resized = false) {
    focusNext.current = gripId(id);
    edit((current) => {
      let changed = current;
      if (from.section_id !== to.section_id) {
        changed = moveItem(changed, id, to.section_id);
        if (!from.auto) changed = putPlaces(changed, from.section_id, size, next.get(from.section_id) ?? []);
      }
      return putPlaces(changed, to.section_id, size, next.get(to.section_id) ?? [], (other) => resized && other === id);
    });
  }

  function announce(item: Item, to: OpenSection, places: Placed[], verb: "moved" | "resized") {
    const place = places.find((other) => other.id === item.item_id)!;
    const where = whereabouts(places, item.item_id, size);
    const section = sections.length > 1 ? ` in ${nameOf(to, sections.indexOf(to))}` : "";
    say(
      verb === "moved"
        ? `${labelOf(item)} moved to ${where}${section}.`
        : `${labelOf(item)} is now ${size === "sm" ? "" : `${place.w} columns wide and `}${place.h} rows tall.`,
    );
  }

  function step(item: Item, from: OpenSection, direction: Direction) {
    const id = item.item_id;
    const next = nudge(from.places, id, direction, columns);
    if (next) {
      put(id, from, from, new Map([[from.section_id, next]]));
      return announce(item, from, next, "moved");
    }
    const to = { up: sections[sections.indexOf(from) - 1], down: sections[sections.indexOf(from) + 1], left: undefined, right: undefined }[direction];
    if (!to) return say(`${labelOf(item)} can't move further ${direction}.`);
    const { x } = from.places.find((place) => place.id === id)!;
    const across = carry(placesNow, id, from.section_id, to.section_id, { x, y: direction === "up" ? endOf(to.places) + 1 : -1 }, columns);
    put(id, from, to, across);
    announce(item, to, across.get(to.section_id)!, "moved");
  }

  function grow(item: Item, section: OpenSection, direction: Direction) {
    const { by, word } = GROWTH[direction];
    const now = section.places.find((place) => place.id === item.item_id)!;
    const next = resize(section.places, item.item_id, { w: now.w + by.w, h: now.h + by.h }, smallest(item), columns);
    if (sameArrangement(next, section.places)) return say(`${labelOf(item)} can't get ${word}.`);
    put(item.item_id, section, section, new Map([[section.section_id, next]]), by.h !== 0);
    announce(item, section, next, "resized");
  }

  function sendTo(item: Item, sectionId: string, where: string) {
    edit((current) => moveItem(current, item.item_id, sectionId));
    focusNext.current = gripId(item.item_id);
    say(`${labelOf(item)} moved to the end of ${where}.`);
  }

  function takeOff(item: Item) {
    focusNext.current = `${base}-undo`;
    edit((current) => removeItem(current, item.item_id), item.pin_id);
    say(`${labelOf(item)} is off the dashboard. Undo brings it back.`);
  }

  function previewOf({ mode, id, from, over, target }: Drag): ReadonlyMap<string, Placed[]> {
    if (mode === "move") return carry(placesNow, id, from, over, target, columns);
    const now = placesNow.get(from) ?? [];
    const item = itemById.get(id);
    return item ? new Map(placesNow).set(from, resize(now, id, { w: target.x, h: target.y }, smallest(item), columns)) : placesNow;
  }

  const { drag, begin, gridRef } = useCardDrag(pitch.x, (dropped) => {
    const [from, to] = [dropped.from, dropped.over].map((id) => sections.find((section) => section.section_id === id));
    const item = itemById.get(dropped.id);
    const next = previewOf(dropped);
    if (!from || !to || !item || (from === to && sameArrangement(next.get(to.section_id)!, to.places))) return;
    put(item.item_id, from, to, next, dropped.mode === "resize");
    announce(item, to, next.get(to.section_id)!, dropped.mode === "move" ? "moved" : "resized");
  });
  const preview = drag ? previewOf(drag) : placesNow;

  useLayoutEffect(() => {
    const target = focusNext.current ? document.getElementById(focusNext.current) : null;
    focusNext.current = null;
    if (!target) return;
    target.focus({ preventScroll: true });
    const card = target.closest("[data-card]");
    if (!card) return;
    void Promise.allSettled(card.getAnimations().map((animation) => animation.finished)).then(() =>
      card.scrollIntoView({ block: "nearest", behavior: scrollBehavior() }),
    );
  });

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const typing = e.target instanceof HTMLElement && e.target.closest("input, textarea, [role=dialog]");
      const key = e.key.toLowerCase();
      if (!(e.ctrlKey || e.metaKey) || e.altKey || typing || (key !== "z" && key !== "y")) return;
      e.preventDefault();
      setDraft(dashboard.dashboard_id, key === "y" || e.shiftKey ? redo(draft) : undo(draft));
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [dashboard.dashboard_id, draft, setDraft]);

  async function save(overwrite = false) {
    const path = ws.path(dashboardPath(dashboard.dashboard_id));
    setSaving(true);
    setError(null);
    setConflict(false);
    try {
      const version = overwrite ? (await apiFetch<DashboardOut>(path)).layout_version : draft.version;
      await apiFetch<DashboardOut>(`${path}/layout`, {
        method: "PUT",
        body: JSON.stringify({ layout_version: version, layout, removed_pin_ids: removed } satisfies SaveLayoutRequest),
      });
      toast("Layout saved.");
      await reload();
      setPresent(undefined);
    } catch (err) {
      if (err instanceof ApiError && err.code === "version_conflict") setConflict(true);
      else setError(errorMessage(err, "Couldn't save the layout."));
      setSaving(false);
    }
  }

  async function dropDraft() {
    setPresent(undefined);
    if (conflict) await reload();
  }

  function addNote(text: string) {
    const itemId = note?.itemId;
    const id = itemId ?? newId();
    edit((current) =>
      itemId ? editItemText(current, itemId, text) : addItem(current, tab.sections[tab.sections.length - 1].section_id, { item_id: id, kind: "text", text, layouts: {} }),
    );
    focusNext.current = gripId(id);
    setNote(null);
    say(itemId ? "Changed the text card." : "Added the text card after the other cards.");
  }

  function newSection() {
    const id = newId();
    edit((current) => addSection(current, tab.tab_id, id));
    focusNext.current = `${base}-${id}`;
    say(`Added a section at the end of ${tab.name ? `“${tab.name}”` : "the dashboard"}.`);
  }

  function newTab() {
    const id = newId();
    edit((current) => addTab(current, id, newId(), "New tab", "Overview"));
    onTab(id);
    focusNext.current = `${base}-tab-name`;
  }

  const actionsFor = (item: Item, section: OpenSection): MenuAction[] => {
    const directions = Object.values(ARROW_KEYS).filter((d) => columns > 1 || d === "up" || d === "down");
    return [
      ...directions.map((d) => ({ label: `Move ${d}`, onSelect: () => step(item, section, d) })),
      ...directions.map((d, i) => ({ label: `Make ${GROWTH[d].word}`, separatorAbove: i === 0, onSelect: () => grow(item, section, d) })),
      ...sections.flatMap((other, at) =>
        other === section ? [] : [{ label: `Move to ${nameOf(other, at)}`, onSelect: () => sendTo(item, other.section_id, nameOf(other, at)) }],
      ),
      ...layout.tabs.flatMap((other) =>
        other === tab
          ? []
          : [{ label: `Move to the “${other.name}” tab`, onSelect: () => sendTo(item, other.sections[other.sections.length - 1].section_id, `the “${other.name}” tab`) }],
      ),
      ...(item.kind === "text" ? [{ label: "Edit text…", separatorAbove: true, onSelect: () => setNote({ itemId: item.item_id, text: item.text ?? "" }) }] : []),
      { label: "Take off the dashboard", danger: true, onSelect: () => takeOff(item) },
    ];
  };

  const changed = hasChanges(draft);
  const boxOf = ({ x, y, w, h }: Place): Box => ({ left: x * pitch.x, top: y * pitch.y, width: w * pitch.x - GAP_PX, height: h * pitch.y - GAP_PX });

  return (
    <div className="space-y-6">
      <div className="sticky top-0 z-40 -mx-[var(--shell-x)] border-b border-border bg-canvas/95 px-[var(--shell-x)] py-2.5 backdrop-blur-md">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
          <div className="flex items-center gap-1">
            <StepButton id={`${base}-undo`} label="Undo" icon="undo" disabled={!changed || saving} onClick={() => setPresent(undo(draft))} />
            <StepButton label="Redo" icon="redo" disabled={draft.future.length === 0 || saving} onClick={() => setPresent(redo(draft))} />
          </div>
          <ActionMenu
            menuLabel="Add to the dashboard"
            triggerText="Add"
            disabled={saving}
            actions={[
              ...(itemsOf(layout).length < MAX_ITEMS ? [{ label: "Text card…", hint: "A note beside the figures", onSelect: () => setNote({ itemId: null, text: "" }) }] : []),
              ...(tab.sections.length < MAX_SECTIONS_ON_TAB ? [{ label: "Section", hint: "A heading with its own cards", onSelect: newSection }] : []),
              ...(layout.tabs.length < MAX_TABS ? [{ label: "Tab", hint: "Cards that load when it is opened", onSelect: newTab }] : []),
            ]}
          />
          {sizes.length > 1 && (
            <Segmented
              label="Arrange for"
              value={size}
              options={sizes.map((value) => ({ value, label: SIZE_NAMES[value].label }))}
              onChange={setChosenSize}
            />
          )}
          <div className="ml-auto flex flex-wrap items-center gap-2">
            {discarding && changed ? (
              <>
                <span className="text-sm text-body">Discard your changes?</span>
                <button type="button" className={dangerConfirmBtnCls} onClick={() => void dropDraft()}>
                  Discard
                </button>
                <button type="button" className={btn.secondary} onClick={() => setDiscarding(false)}>
                  Keep editing
                </button>
              </>
            ) : (
              <>
                <button type="button" className={btn.secondary} disabled={saving} onClick={() => (changed ? setDiscarding(true) : void dropDraft())}>
                  {changed ? "Discard" : "Cancel"}
                </button>
                <button type="button" className={btn.primary} disabled={!changed || saving} onClick={() => void save()}>
                  {saving && <Spinner />}
                  Save layout
                </button>
              </>
            )}
          </div>
        </div>
      </div>

      <p role="status" className="sr-only">
        {said}
      </p>

      {error && <Notice tone="err" title={error} />}
      {conflict && (
        <Notice
          tone="warn"
          title="This dashboard changed in another tab"
          action={
            <>
              <button type="button" className={btn.secondary} onClick={() => void save(true)}>
                Save mine over it
              </button>
              <button type="button" className={btn.primary} onClick={() => void dropDraft()}>
                Reload to see it
              </button>
            </>
          }
        >
          Reloading leaves your changes behind. Saving yours keeps the other arrangement under earlier versions.
        </Notice>
      )}

      <p id={`${base}-help`} className="text-sm leading-relaxed text-secondary">
        <span className="[@media(pointer:coarse)]:hidden">Drag a card to move it, or pull its corner to resize it. </span>
        <span className="hidden [@media(pointer:coarse)]:inline">Drag a card by its handle to move it, or pull its corner to resize it. </span>
        <span className="[@media(pointer:coarse)]:sr-only">
          On a keyboard, the arrow keys move the selected card, Shift with an arrow key resizes it, and Delete takes it off.
        </span>
      </p>

      {size !== "lg" && (
        <p className="flex flex-wrap items-center gap-x-3 text-sm text-body">
          {arrangedAt(tab, size)
            ? `${SIZE_NAMES[size].many} have their own arrangement here.`
            : `${SIZE_NAMES[size].many} follow the larger arrangement, in the order it reads. Move or resize a card to give them their own.`}
          {arrangedAt(tab, size) && (
            <button type="button" className={textBtnLgCls} onClick={() => edit((current) => forgetPlaces(current, tab.tab_id, size))}>
              Follow the larger one again
            </button>
          )}
        </p>
      )}

      {layout.tabs.length > 1 && (
        <div className="space-y-3">
          <DashboardTabs tabs={layout.tabs} open={tab.tab_id} onOpen={onTab} />
          <div className="flex flex-wrap items-center gap-1">
            <InlineName
              id={`${base}-tab-name`}
              value={tab.name}
              label="Name of this tab"
              placeholder="Tab name"
              maxLength={60}
              required
              onChange={(name) => edit((current) => renameTab(current, tab.tab_id, name))}
            />
            <StepButton label="Move this tab left" icon="arrow-left" disabled={tabAt === 0} onClick={() => edit((current) => shiftTab(current, tab.tab_id, -1))} />
            <StepButton label="Move this tab right" icon="arrow-right" disabled={tabAt === layout.tabs.length - 1} onClick={() => edit((current) => shiftTab(current, tab.tab_id, 1))} />
            <button
              type="button"
              className={btn.ghost}
              title="Its cards join the tab beside it"
              onClick={() => {
                const heir = layout.tabs[tabAt === 0 ? 1 : tabAt - 1];
                edit((current) => removeTab(current, tab.tab_id));
                onTab(heir.tab_id);
                say(`Removed the tab. Its cards are on “${heir.name}” now.`);
              }}
            >
              Remove tab
            </button>
          </div>
        </div>
      )}

      <TabPanel tabs={layout.tabs} open={tab.tab_id}>
        <div className="mx-auto space-y-6" style={{ width: canvasWidth }}>
          {sections.map((section, at) => {
            const { section_id: id, places } = section;
            const shown = preview.get(id) ?? places;
            const placeById = new Map([...places, ...shown].map((place) => [place.id, place]));
            // Cards keep their order in the page while one is dragged, and a section never shrinks under the pointer.
            const rows = Math.max(endOf(shown), drag ? endOf(places) : 0, EMPTY_SECTION_ROWS);
            const landing = drag?.mode === "move" && drag.over === id ? shown.find((place) => place.id === drag.id) : undefined;
            return (
              <section key={id} aria-label={capital(nameOf(section, at))} className="space-y-3">
                <div className="flex flex-wrap items-center gap-1">
                  <InlineName
                    id={`${base}-${id}`}
                    value={section.title}
                    label={`Heading of section ${at + 1}`}
                    placeholder="Heading for these cards (optional)"
                    maxLength={120}
                    onChange={(title) => edit((current) => editSection(current, id, { title }))}
                  />
                  {sections.length > 1 && (
                    <>
                      <StepButton label={`Move ${nameOf(section, at)} up`} icon="arrow-up" disabled={at === 0} onClick={() => edit((current) => shiftSection(current, id, -1))} />
                      <StepButton
                        label={`Move ${nameOf(section, at)} down`}
                        icon="arrow-down"
                        disabled={at === sections.length - 1}
                        onClick={() => edit((current) => shiftSection(current, id, 1))}
                      />
                    </>
                  )}
                  {(section.title || sections.length > 1) && (
                    <ActionMenu
                      menuLabel={`Options for ${nameOf(section, at)}`}
                      triggerText="Section"
                      triggerLabel={`Options for ${nameOf(section, at)}`}
                      triggerClassName={btn.ghost}
                      actions={[
                        ...(section.title
                          ? [
                              {
                                label: "Folded at first",
                                hint: "Shows only the heading until someone opens it",
                                checked: section.collapsed,
                                onSelect: () => edit((current) => editSection(current, id, { collapsed: !section.collapsed })),
                              },
                            ]
                          : []),
                        ...(sections.length > 1
                          ? [
                              {
                                label: "Remove section",
                                hint: "Its cards join the section beside it",
                                danger: true,
                                onSelect: () => {
                                  edit((current) => removeSection(current, id));
                                  say(`Removed ${nameOf(section, at)}. Its cards joined the section beside it.`);
                                },
                              },
                            ]
                          : []),
                      ]}
                    />
                  )}
                </div>
                <ul
                  ref={gridRef(id)}
                  aria-label={`Cards in ${nameOf(section, at)}`}
                  className={cx("relative select-none", section.items.length === 0 && "rounded-xl border border-dashed border-border-strong")}
                  style={{ height: rows * pitch.y - GAP_PX }}
                >
                  {landing && <li aria-hidden="true" className="absolute rounded-xl border-2 border-dashed border-focus/70 bg-focus/[0.06]" style={boxOf(landing)} />}
                  {[...places].sort(byPosition).map(({ id: itemId }) => {
                    const item = itemById.get(itemId)!;
                    const box = boxOf(placeById.get(itemId)!);
                    return (
                      <EditCard
                        key={itemId}
                        itemId={itemId}
                        label={labelOf(item)}
                        pin={pinOf(pins, item)}
                        text={item.text}
                        look={{ compact: isCompact(kindOf(item), box.width), fill: !section.auto, heading: section.title ? "h3" : "h2" }}
                        box={box}
                        held={drag?.mode === "move" && drag.id === itemId ? drag.drawn : null}
                        oneColumn={columns === 1}
                        helpId={`${base}-help`}
                        actions={actionsFor(item, section)}
                        onGrab={(e, mode) => !saving && begin(e, itemId, id, mode)}
                        onKeyDown={(e) => {
                          const direction = ARROW_KEYS[e.key];
                          if (saving || (!direction && e.key !== "Delete" && e.key !== "Backspace") || e.ctrlKey || e.metaKey || e.altKey) return;
                          e.preventDefault();
                          if (!direction) takeOff(item);
                          else if (e.shiftKey) grow(item, section, direction);
                          else step(item, section, direction);
                        }}
                        onMeasure={measure}
                      />
                    );
                  })}
                  {section.items.length === 0 && !landing && (
                    <li className="flex h-full items-center justify-center text-sm text-secondary">Drag cards here, or use “Move to” on a card.</li>
                  )}
                </ul>
              </section>
            );
          })}
        </div>
      </TabPanel>

      <TextCardDialog text={note?.text ?? null} onSave={addNote} onClose={() => setNote(null)} />
    </div>
  );
}
