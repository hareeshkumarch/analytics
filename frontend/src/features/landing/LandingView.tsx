"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { ConnectorLogo, ProviderLogo } from "@/components/ConnectorLogo";
import { Icon, type IconName } from "@/components/Icon";
import { LogoMark } from "@/components/Logo";
import { ThemeToggle } from "@/components/ThemeToggle";
import { btn, btnLg, cx } from "@/components/ui";
import { LandingCloud } from "@/features/landing/LandingCloud";
import { Reveal, prefersReducedMotion } from "@/features/landing/motion";
import { CONNECTORS, type ConnectorId } from "@/lib/connectors";
import { providerLabel } from "@/lib/workspace";

const SECTIONS = [
  { id: "how", label: "How it works" },
  { id: "trust", label: "Why trust it" },
  { id: "connectors", label: "Connectors" },
] as const;

const STEPS = [
  {
    title: "Connect a source",
    body: "Upload a CSV, Excel or Parquet file, or connect PostgreSQL, MySQL, BigQuery, Stripe and more. Ledgerline imports a read-only snapshot and never writes to your source.",
  },
  {
    title: "Approve what the numbers mean",
    body: "Ledgerline proposes a definition for each metric, such as revenue or order count. Rename, remove or add metrics, then approve them. Answers only use approved definitions.",
  },
  {
    title: "Ask in plain language",
    body: "Quick answers one focused question. Deep plans several steps and checks the evidence before it answers. Follow up in the same conversation.",
  },
];

const FEATURES: { icon: IconName; title: string; body: string }[] = [
  { icon: "search", title: "Every figure has a source", body: "Click a number in an answer to see the rows it came from and how it was worked out." },
  {
    icon: "database",
    title: "No invented numbers",
    body: "The model can't make a figure up. Every calculation it asks for is checked against your data's structure and run on a read-only copy.",
  },
  { icon: "check", title: "Checked before you read it", body: "Answers are verified against the checks set for the question, and any limitation is listed in plain words." },
  {
    icon: "grid",
    title: "Answers that stay current",
    body: "Pin an answer to the Dashboard. Re-run it when new data arrives or on a schedule, and set an alert on its headline figure.",
  },
  { icon: "gauge", title: "Costs you can see", body: "Every question has a limit on model calls and time. Usage shows tokens and cost for each question and each model." },
];

/** A dozen familiar sources; the full catalog is on the Data page. Short labels, since the catalog's are form titles. */
const CONNECTOR_PICKS: { id: ConnectorId; label: string }[] = [
  { id: "file", label: "CSV, Excel, Parquet" },
  { id: "postgresql", label: "PostgreSQL" },
  { id: "mysql", label: "MySQL" },
  { id: "bigquery", label: "BigQuery" },
  { id: "stripe", label: "Stripe" },
  { id: "hubspot", label: "HubSpot" },
  { id: "airtable", label: "Airtable" },
  { id: "google_sheets", label: "Google Sheets" },
  { id: "s3", label: "Amazon S3" },
  { id: "supabase", label: "Supabase" },
  { id: "github", label: "GitHub" },
  { id: "rest_json", label: "Any REST JSON API" },
];

const PROVIDERS = ["openai", "anthropic", "gemini", "groq", "xai", "kimi", "nvidia_nim"];

const APP_LINKS = [
  { href: "/ask", label: "Ask" },
  { href: "/data", label: "Data" },
  { href: "/dashboard", label: "Dashboard" },
  { href: "/usage", label: "Usage" },
  { href: "/settings", label: "Settings" },
];

const container = "mx-auto w-full max-w-[1120px] px-5 sm:px-8";
const eyebrow = "text-xs font-medium uppercase tracking-[0.16em] text-secondary";
const sectionTitle = "font-display text-[30px] font-[360] leading-[1.15] tracking-[-0.02em] text-ink sm:text-[40px]";
const sectionCls = "border-t border-border py-16 focus:outline-none sm:py-24 md:scroll-mt-14";

/** Scrolls to a section of this page (smoothly unless reduced motion is on) and moves focus there. */
function jumpTo(event: React.MouseEvent<HTMLAnchorElement>, id: string) {
  const target = document.getElementById(id);
  if (!target) return;
  event.preventDefault();
  target.scrollIntoView({ behavior: prefersReducedMotion() ? "auto" : "smooth", block: "start" });
  target.focus({ preventScroll: true });
  window.history.replaceState(null, "", `#${id}`);
}

function Arrow() {
  return <Icon name="arrow-up" className="h-4 w-4 rotate-90 transition-transform duration-150 ease-out group-hover:translate-x-0.5" />;
}

/**
 * The product's front door at "/". It renders without the app shell (see AppShell).
 *
 * It is built around one interactive piece, the dot cloud (LandingCloud), rather than rows of cards: the headline,
 * the cloud that gathers into an answer, three numbered steps, a short ruled list of reasons to trust the answers,
 * the sources and models it works with, and a way in. It deliberately does not replay the app's own screens, show
 * queries, or use card-like panels.
 *
 * Motion: ledger ruling is drawn across the hero and the headline rises in once on load (CSS, so it plays before
 * the script arrives), the cloud gathers once when it is scrolled to and then follows the pointer, and the
 * sections below reveal once. All of it is switched off for reduced motion, and none of it moves the layout.
 */
export function LandingView() {
  const [scrolled, setScrolled] = useState(false);

  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 8);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  return (
    <div className="min-h-screen bg-canvas text-ink">
      {/* The bar is clear over the hero and gains its edge and backing once the page moves under it. */}
      <header
        className={cx(
          "sticky top-0 z-40 border-b transition-[background-color,border-color] duration-200",
          scrolled ? "border-border bg-canvas/90 backdrop-blur-md" : "border-transparent",
        )}
      >
        <div className={cx(container, "flex h-14 items-center gap-4")}>
          <Link href="/" aria-label="Ledgerline home" className="flex items-center gap-2 rounded-md">
            <LogoMark className="h-6 w-6" />
            <span className="font-display text-[19px] font-medium leading-none tracking-[-0.01em]">Ledgerline</span>
          </Link>
          <nav aria-label="On this page" className="ml-auto hidden items-center gap-1 md:flex">
            {SECTIONS.map((s) => (
              <a key={s.id} href={`#${s.id}`} onClick={(e) => jumpTo(e, s.id)} className={cx(btn.ghost, "text-body hover:text-ink")}>
                {s.label}
              </a>
            ))}
          </nav>
          <div className="ml-auto flex items-center gap-2 md:ml-2">
            <ThemeToggle compact />
            <Link href="/ask" className={btn.primary}>
              Open app
            </Link>
          </div>
        </div>
      </header>

      <main id="main" tabIndex={-1} className="focus:outline-none">
        <section className="relative isolate overflow-hidden">
          <div
            aria-hidden="true"
            className="bg-ledger-lines pointer-events-none absolute inset-x-0 top-0 -z-10 h-[600px] animate-[wipe-right_1400ms_cubic-bezier(0.16,1,0.3,1)_backwards]"
          />
          <div className={cx(container, "pt-12 text-center sm:pt-20")}>
            <p className={cx(eyebrow, "animate-rise")}>Evidence-backed analytics</p>
            {/* Each line slides up from behind its own baseline; the padding keeps descenders from being clipped. */}
            <h1 className="mt-5 font-display text-[clamp(2.5rem,7vw,4.75rem)] font-[360] leading-[1.04] tracking-[-0.025em] text-ink">
              <span className="block overflow-hidden pb-[0.14em]">
                <span className="block animate-line-up [animation-delay:80ms]">Ask your data.</span>
              </span>
              <span className="-mt-[0.14em] block overflow-hidden pb-[0.14em]">
                <span className="block animate-line-up [animation-delay:200ms]">Check every number.</span>
              </span>
            </h1>
            <p className="mx-auto mt-5 max-w-[620px] animate-rise text-md leading-relaxed text-body [animation-delay:420ms] sm:text-lg">
              Ledgerline answers questions about your business data in plain language, and shows the working behind every figure.
            </p>
            <div className="mt-8 flex animate-rise flex-wrap items-center justify-center gap-3 [animation-delay:520ms]">
              <Link href="/ask" className={cx(btnLg.primary, "group")}>
                Ask a question
                <Arrow />
              </Link>
              <a href="#how" onClick={(e) => jumpTo(e, "how")} className={btnLg.secondary}>
                See how it works
              </a>
            </div>
            {/* Dots only where the three fit on one line; on a phone they stack without them. */}
            <ul className="mt-6 flex animate-rise flex-col items-center justify-center gap-x-5 gap-y-1 text-sm text-secondary [animation-delay:620ms] sm:flex-row">
              <li>Runs on your machine</li>
              <li aria-hidden="true" className="max-sm:hidden">
                ·
              </li>
              <li>Read-only snapshots</li>
              <li aria-hidden="true" className="max-sm:hidden">
                ·
              </li>
              <li>{CONNECTORS.length} connectors</li>
            </ul>
          </div>

          <div className={cx(container, "animate-rise pb-14 pt-6 [animation-delay:720ms] sm:pb-20 sm:pt-8")}>
            <LandingCloud />
          </div>
        </section>

        <section id="how" tabIndex={-1} aria-labelledby="how-title" className={sectionCls}>
          <div className={container}>
            <Reveal>
              <p className={eyebrow}>How it works</p>
              <h2 id="how-title" className={cx(sectionTitle, "mt-3 max-w-[18ch]")}>
                From raw tables to an answer you can check
              </h2>
            </Reveal>
            {/* Three numbered steps under a rule that draws itself; no boxes. */}
            <ol className="mt-12 grid gap-10 md:grid-cols-3 md:gap-8">
              {STEPS.map((step, i) => (
                <Reveal as="li" key={step.title} delay={i * 120}>
                  <span aria-hidden="true" className="reveal-rule block h-px w-full bg-ink/40" />
                  <span aria-hidden="true" className="mt-5 block font-display text-[40px] font-[340] leading-none text-secondary tabular-nums">
                    0{i + 1}
                  </span>
                  <h3 className="mt-4 text-[17px] font-semibold leading-snug text-ink">{step.title}</h3>
                  <p className="mt-2 text-md leading-relaxed text-body">{step.body}</p>
                </Reveal>
              ))}
            </ol>
          </div>
        </section>

        <section id="trust" tabIndex={-1} aria-labelledby="trust-title" className={sectionCls}>
          <div className={cx(container, "grid gap-x-16 gap-y-8 lg:grid-cols-[minmax(0,4fr)_minmax(0,7fr)]")}>
            <Reveal>
              <p className={eyebrow}>Why trust it</p>
              <h2 id="trust-title" className={cx(sectionTitle, "mt-3")}>
                Built so you never have to take a number on faith
              </h2>
            </Reveal>
            {/* A ruled list, like lines in a ledger, instead of a grid of cards. */}
            <ul>
              {FEATURES.map((feature, i) => (
                <li key={feature.title} className="border-t border-border last:border-b">
                  <Reveal delay={i * 70} className="flex gap-4 py-5">
                    <Icon name={feature.icon} className="mt-1 h-4 w-4 text-secondary" />
                    <div className="min-w-0">
                      <h3 className="text-[17px] font-semibold leading-snug text-ink">{feature.title}</h3>
                      <p className="mt-1 text-md leading-relaxed text-body">{feature.body}</p>
                    </div>
                  </Reveal>
                </li>
              ))}
            </ul>
          </div>
        </section>

        <section id="connectors" tabIndex={-1} aria-labelledby="connectors-title" className={sectionCls}>
          <div className={container}>
            <Reveal>
              <p className={eyebrow}>Connectors</p>
              <h2 id="connectors-title" className={cx(sectionTitle, "mt-3 max-w-[16ch]")}>
                Bring the data you already have
              </h2>
              <p className="mt-4 max-w-[560px] text-md leading-relaxed text-body">
                Files, databases, warehouses and business apps. Each import is a read-only snapshot, so a question always runs against data that
                can&apos;t change underneath it.
              </p>
            </Reveal>
            {/* Names in a flowing line rather than a wall of tiles. */}
            <Reveal delay={80}>
              <ul className="mt-9 flex flex-wrap gap-x-7 gap-y-4">
                {CONNECTOR_PICKS.map((c) => (
                  <li key={c.id} className="flex items-center gap-2.5 text-base text-ink">
                    <ConnectorLogo id={c.id} />
                    {c.label}
                  </li>
                ))}
              </ul>
              <Link href="/data" className={cx(btnLg.secondary, "group mt-9")}>
                See all {CONNECTORS.length} connectors
                <Arrow />
              </Link>
            </Reveal>

            <Reveal className="mt-14 border-t border-border pt-8">
              <p className="text-sm text-secondary">Answers come from the model provider you choose, with routing for cost, speed or quality. Add a key in Settings.</p>
              <ul className="mt-4 flex flex-wrap gap-x-6 gap-y-3">
                {PROVIDERS.map((id) => (
                  <li key={id} className="flex items-center gap-2 text-base text-ink">
                    <ProviderLogo providerId={id} />
                    {providerLabel(id)}
                  </li>
                ))}
              </ul>
            </Reveal>
          </div>
        </section>

        <section aria-labelledby="start-title" className="border-t border-border py-16 sm:py-24">
          <div className={container}>
            <Reveal className="flex flex-col items-start gap-8 rounded-xl bg-ink px-6 py-12 text-canvas sm:px-12 sm:py-16 lg:flex-row lg:items-center lg:justify-between">
              <div>
                <h2 id="start-title" className="font-display text-[30px] font-[360] leading-[1.15] tracking-[-0.02em] sm:text-[40px]">
                  Ask your first question.
                </h2>
                <p className="mt-3 max-w-[520px] text-md leading-relaxed text-canvas/75">
                  Ledgerline runs on your own machine. Start with the built-in sample data, or bring a file of your own.
                </p>
              </div>
              <div className="flex flex-wrap gap-3 lg:shrink-0">
                <Link href="/ask" className={cx(btnLg.onInk, "group")}>
                  Open Ledgerline
                  <Arrow />
                </Link>
                <Link href="/data" className={btnLg.onInkOutline}>
                  Add your data
                </Link>
              </div>
            </Reveal>
          </div>
        </section>
      </main>

      <footer className="border-t border-border">
        <div className={cx(container, "flex flex-col gap-6 py-10 sm:flex-row sm:items-center sm:justify-between")}>
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <span className="flex items-center gap-2">
              <LogoMark className="h-5 w-5" />
              <span className="font-display text-[17px] font-medium leading-none tracking-[-0.01em]">Ledgerline</span>
            </span>
            <span className="text-sm text-secondary">Local, evidence-backed analytics.</span>
          </div>
          <nav aria-label="App pages" className="flex flex-wrap gap-x-5 gap-y-2 text-sm">
            {APP_LINKS.map((link) => (
              <Link key={link.href} href={link.href} className="rounded-sm text-body underline-offset-4 transition-colors hover:text-ink hover:underline">
                {link.label}
              </Link>
            ))}
          </nav>
        </div>
      </footer>
    </div>
  );
}
