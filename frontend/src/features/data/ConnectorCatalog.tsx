"use client";

import React, { useId, useState } from "react";
import { ConnectorLogo } from "@/components/ConnectorLogo";
import { Icon } from "@/components/Icon";
import { SampleDataButton } from "@/components/SampleDataButton";
import { EmptyState, FilterChips, SearchInput, Spinner, btn, cx } from "@/components/ui";
import { CATEGORY_LABELS, CONNECTORS, CONNECTOR_BY_ID, ConnectorCategory, ConnectorDef, ConnectorId } from "@/lib/connectors";
import type { SnapshotSummary } from "@/lib/workspace";

type CategoryFilter = ConnectorCategory | "all";

const CATEGORIES = Object.keys(CATEGORY_LABELS) as ConnectorCategory[];

/** The ways most people bring data in; everything else waits under "More sources". */
const MAIN_IDS: ConnectorId[] = ["file", "sheets_public"];
const MAIN = MAIN_IDS.map((id) => CONNECTOR_BY_ID.get(id)).filter((c): c is ConnectorDef => Boolean(c));
const CATEGORY_ORDER = Object.keys(CATEGORY_LABELS) as ConnectorCategory[];
/** Grouped by kind, in the order of the category chips, so a database never sits between two storage services. */
const MORE_LISTED = CONNECTORS.filter((c) => !MAIN_IDS.includes(c.id) && !c.hidden).sort(
  (a, b) => CATEGORY_ORDER.indexOf(a.category) - CATEGORY_ORDER.indexOf(b.category),
);

const SEARCH_TEXT = new Map(
  CONNECTORS.map((c) => [c.id, [c.label, c.sublabel, c.basedOn, CATEGORY_LABELS[c.category], ...(c.keywords ?? [])].join(" ").toLowerCase()])
);

const cardBtnCls =
  "flex h-full w-full items-start gap-3 bg-surface p-3.5 text-left transition-colors duration-150 hover:bg-panel focus-visible:[outline-offset:-2px] disabled:cursor-wait";
const gridCls = "grid grid-cols-1 border-l border-t border-border";
const cellCls = "border-b border-r border-border";

function CardText({ title, body }: { title: string; body: React.ReactNode }) {
  return (
    <span className="min-w-0 flex-1">
      <span className="block text-base font-medium leading-snug text-ink">{title}</span>
      <span className="mt-0.5 block text-xs leading-snug text-secondary">{body}</span>
    </span>
  );
}

export function ConnectorCatalog({
  onSelect,
  onSampleImported,
}: {
  onSelect: (id: ConnectorId) => void;
  /** When set, the sample data is offered as one of the main choices. */
  onSampleImported?: (snapshot: SnapshotSummary) => void;
}) {
  const moreId = useId();
  const [moreOpen, setMoreOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState<CategoryFilter>("all");

  const q = query.trim().toLowerCase();
  // A search looks through every source, the main ones and the hidden private Google Sheets set-up included.
  const matches = q ? CONNECTORS.filter((c) => SEARCH_TEXT.get(c.id)?.includes(q)) : MORE_LISTED;
  const visible = category === "all" ? matches : matches.filter((c) => c.category === category);
  const options = [
    { value: "all" as const, label: "All", count: matches.length },
    ...CATEGORIES.map((cat) => ({ value: cat, label: CATEGORY_LABELS[cat], count: matches.filter((c) => c.category === cat).length })).filter(
      (o) => o.count > 0 || o.value === category
    ),
  ];

  return (
    <div className="space-y-4">
      <ul role="list" aria-label="Main ways to add data" className={cx(gridCls, onSampleImported ? "sm:grid-cols-3" : "sm:grid-cols-2")}>
        {MAIN.map((c) => (
          <li key={c.id} className={cellCls}>
            <button type="button" onClick={() => onSelect(c.id)} className={cardBtnCls}>
              <ConnectorLogo id={c.id} size="md" />
              <CardText title={c.label} body={c.sublabel} />
            </button>
          </li>
        ))}
        {onSampleImported && (
          <li className={cellCls}>
            <SampleDataButton className={cardBtnCls} onImported={onSampleImported}>
              {(busy) => (
                <>
                  <span aria-hidden="true" className="inline-flex h-10 w-10 shrink-0 items-center justify-center text-secondary">
                    {busy ? <Spinner /> : <Icon name="database" className="h-[22px] w-[22px]" />}
                  </span>
                  <CardText
                    title={busy ? "Importing sample…" : "Try sample data"}
                    body="A small shop's orders, refunds, fees and payouts, to see how it works"
                  />
                </>
              )}
            </SampleDataButton>
          </li>
        )}
      </ul>

      <div className="border-t border-border pt-3">
        <button
          type="button"
          aria-expanded={moreOpen}
          aria-controls={moreId}
          onClick={() => setMoreOpen((o) => !o)}
          className="flex min-h-[40px] w-full items-center justify-between gap-3 rounded-md text-left"
        >
          <span className="min-w-0">
            <span className="block text-sm font-medium text-ink">More sources ({MORE_LISTED.length})</span>
            <span className="block text-xs text-secondary">Databases, cloud storage, Stripe, HubSpot, Airtable and more</span>
          </span>
          <Icon name="chevron-down" className={cx("h-4 w-4 shrink-0 text-secondary", moreOpen && "rotate-180")} />
        </button>

        {moreOpen && (
          <div id={moreId} className="mt-3 space-y-4">
            <SearchInput label="Search connectors" placeholder="Search sources" value={query} onChange={setQuery} />
            <FilterChips label="Connector category" options={options} value={category} onChange={setCategory} />
            {visible.length === 0 ? (
              <EmptyState
                title="No sources match"
                body="Try another word, such as a product name or a file type."
                action={
                  <button
                    type="button"
                    className={btn.secondary}
                    onClick={() => {
                      setQuery("");
                      setCategory("all");
                    }}
                  >
                    Clear filters
                  </button>
                }
              />
            ) : (
              <ul role="list" aria-label="Connectors" className={cx(gridCls, "sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-4")}>
                {visible.map((c) => (
                  <li key={c.id} className={cellCls}>
                    <button type="button" onClick={() => onSelect(c.id)} className={cardBtnCls}>
                      <ConnectorLogo id={c.id} size="md" />
                      <CardText title={c.label} body={c.sublabel} />
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
