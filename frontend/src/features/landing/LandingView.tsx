"use client";

import React, { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { ConnectorLogo, ProviderLogo } from "@/components/ConnectorLogo";
import { Icon, type IconName } from "@/components/Icon";
import { LogoMark } from "@/components/Logo";
import { ThemeToggle } from "@/components/ThemeToggle";
import { btn, btnLg, coarseTallCls, cx, navActiveCls, popoverCls, touchAreaCls } from "@/components/ui";
import { LandingAsk } from "@/features/landing/LandingAsk";
import { LandingPath } from "@/features/landing/LandingPath";
import { Reveal, prefersReducedMotion, useInViewOnce, useIsoLayoutEffect } from "@/features/landing/motion";
import { CONNECTORS, type ConnectorId } from "@/lib/connectors";
import { providerLabel } from "@/lib/workspace";

/** Sections of this page. The first three sit left of the logo in the top bar, the last one on its right. */
const SECTIONS = [
  { id: "how", label: "How it works" },
  { id: "trust", label: "Why trust it" },
  { id: "connectors", label: "Connectors" },
  { id: "faq", label: "FAQ" },
] as const;

type Section = (typeof SECTIONS)[number];

const APP_LINKS: { href: string; label: string; hint: string; icon: IconName }[] = [
  { href: "/ask", label: "Ask", hint: "Ask a question in plain language", icon: "chat" },
  { href: "/data", label: "Data", hint: "Connect a source and approve its definitions", icon: "database" },
  { href: "/dashboard", label: "Dashboard", hint: "Pinned answers that stay current", icon: "grid" },
  { href: "/usage", label: "Usage", hint: "Tokens and cost for every question", icon: "gauge" },
  { href: "/settings", label: "Settings", hint: "Model keys and routing", icon: "sliders" },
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

/** Figures about the product itself. Each is counted from this code or is true by design, never an estimate. */
const FACTS = [
  { value: CONNECTORS.length, label: "sources you can connect" },
  { value: PROVIDERS.length, label: "model providers to choose from" },
  { value: 1, label: "machine it runs on, your own" },
  { value: 0, label: "writes to your data, ever" },
];

const FEATURES: { icon: IconName; title: string; body: string }[] = [
  { icon: "search", title: "Every figure has a source", body: "Click a number in an answer to see the rows it came from and how it was worked out." },
  {
    icon: "database",
    title: "No SQL from the model",
    body: "The model never writes a query itself. Every calculation it asks for is checked against your data's structure and run on a read-only copy.",
  },
  { icon: "check", title: "Checked before you read it", body: "Every figure in an answer is matched against the query results it cites. Anything that doesn't match is flagged, and any limitation is listed in plain words." },
  {
    icon: "grid",
    title: "Answers that stay current",
    body: "Pin an answer to the Dashboard. Re-run it when new data arrives or on a schedule, and set an alert on its headline figure.",
  },
  { icon: "gauge", title: "Costs you can see", body: "Every question has a limit on model calls and time. Usage shows tokens and cost for each question and each model." },
];

const QUESTIONS = [
  { q: "Where does Ledgerline run?", a: "On your own machine. The app listens on localhost only, and there is no account to create." },
  { q: "Does it change my data?", a: "No. It imports a read-only snapshot and works on that copy. Your source is never written to." },
  {
    q: "How do I know a number is right?",
    a: "Every figure in an answer opens the rows it came from. Answers are also checked against the criteria set for the question, and anything that could not be checked is listed with the answer.",
  },
  {
    q: "Which models can I use?",
    a: "OpenAI, Anthropic, Gemini, Groq, xAI, Kimi and NVIDIA NIM. Add your own key in Settings; routing presets then pick models for cost, speed or quality, and fall back if one fails.",
  },
  {
    q: "What does a question cost?",
    a: "You pay your model provider directly. Each question has a limit on model calls and time, you can set a cost limit per question, and the Usage page shows tokens and cost for every question and model.",
  },
  {
    q: "What kinds of questions can I ask?",
    a: "Totals, breakdowns, comparisons between periods, trends and distributions over the data you have approved. Quick is for one focused question; Deep plans several steps and checks its evidence.",
  },
];

// One width for everything, the top bar included, so every edge on the page lines up. 1280px leaves a laptop
// screen a modest margin instead of a wide empty band down each side.
const container = "mx-auto w-full max-w-[1280px] px-5 sm:px-8 lg:px-10";
const eyebrow = "text-xs font-medium uppercase tracking-[0.16em] text-secondary";
const sectionTitle = "font-display text-[30px] font-[360] leading-[1.15] tracking-[-0.02em] text-ink sm:text-[40px]";
// scroll-mt clears the top bar, which stays in the window, when a section is jumped to.
const sectionCls = "scroll-mt-20 border-t border-border py-16 focus:outline-none sm:py-20";
/** A link in the top bar. Its colour comes from `navIdleCls` or, for the section being read, `navActiveCls`. */
const navLinkCls =
  "inline-flex min-h-[32px] shrink-0 select-none items-center gap-1.5 rounded-md px-3 text-base font-medium transition-colors duration-100";
const navIdleCls = "text-body hover:bg-ink/[0.07] hover:text-ink dark:hover:bg-ink/[0.1]";
/** A row of the menu that replaces the bar's links on narrow screens: thumb height. */
const menuRowCls = "flex min-h-[44px] items-center gap-3 rounded-md px-3 text-md text-ink transition-colors hover:bg-ink/[0.07] dark:hover:bg-ink/[0.1]";
/** A footer link. On touch screens it becomes a 44px row, and its list drops the gap that rows that tall don't need. */
const footLinkCls = `rounded-sm text-body underline-offset-4 transition-colors hover:text-ink hover:underline [@media(pointer:coarse)]:inline-flex [@media(pointer:coarse)]:items-center ${coarseTallCls}`;
const footListCls = "mt-3 space-y-2 text-sm [@media(pointer:coarse)]:mt-1 [@media(pointer:coarse)]:space-y-0";

function scrollBehavior(): ScrollBehavior {
  return prefersReducedMotion() ? "auto" : "smooth";
}

/** Scrolls to a section of this page (smoothly unless reduced motion is on) and moves focus there. */
function jumpTo(event: React.MouseEvent<HTMLAnchorElement>, id: string) {
  const target = document.getElementById(id);
  if (!target) return;
  event.preventDefault();
  target.scrollIntoView({ behavior: scrollBehavior(), block: "start" });
  target.focus({ preventScroll: true });
  window.history.replaceState(null, "", `#${id}`);
}

function Arrow() {
  return <Icon name="arrow-up" className="h-4 w-4 rotate-90 transition-transform duration-150 ease-out group-hover:translate-x-0.5" />;
}

/**
 * A number that counts up from zero the first time it is seen. It is rendered at its final value, and only set
 * back to zero once the script knows it is still below the fold and motion is allowed, so it reads correctly
 * without the script and never visibly resets.
 */
function Counted({ to }: { to: number }) {
  const [ref, seen] = useInViewOnce<HTMLSpanElement>(0.6);
  const [value, setValue] = useState(to);
  const armed = useRef(false);

  useIsoLayoutEffect(() => {
    const el = ref.current;
    if (!el || to === 0 || prefersReducedMotion() || typeof IntersectionObserver === "undefined") return;
    if (el.getBoundingClientRect().top < window.innerHeight * 0.92) return;
    armed.current = true;
    setValue(0);
  }, [ref, to]);

  useEffect(() => {
    if (!seen || !armed.current) return;
    armed.current = false;
    let frame = 0;
    const start = performance.now();
    const tick = (now: number) => {
      const progress = Math.min(1, (now - start) / 900);
      setValue(Math.round(to * (1 - (1 - progress) ** 3)));
      if (progress < 1) frame = window.requestAnimationFrame(tick);
    };
    frame = window.requestAnimationFrame(tick);
    return () => {
      window.cancelAnimationFrame(frame);
      setValue(to);
    };
  }, [seen, to]);

  return <span ref={ref}>{value}</span>;
}

/** Closes a panel on Escape (returning focus to its button), on a press outside it, or when focus moves out of it. */
function useDismiss(
  open: boolean,
  setOpen: (open: boolean) => void,
  root: React.RefObject<HTMLElement | null>,
  button: React.RefObject<HTMLElement | null>,
) {
  useEffect(() => {
    if (!open) return;
    const outside = (target: EventTarget | null) => !root.current?.contains(target as Node | null);
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      setOpen(false);
      button.current?.focus();
    };
    const onPointer = (e: PointerEvent) => {
      if (outside(e.target)) setOpen(false);
    };
    const onFocus = (e: FocusEvent) => {
      if (outside(e.target)) setOpen(false);
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("pointerdown", onPointer);
    document.addEventListener("focusin", onFocus);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("pointerdown", onPointer);
      document.removeEventListener("focusin", onFocus);
    };
  }, [open, setOpen, root, button]);
}

/** The section crossing the middle of the window, so the top bar can mark where the reader is. */
function useCurrentSection(): Section["id"] | null {
  const [current, setCurrent] = useState<Section["id"] | null>(null);

  useEffect(() => {
    if (typeof IntersectionObserver === "undefined") return;
    const inBand = new Set<string>();
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) inBand.add(entry.target.id);
          else inBand.delete(entry.target.id);
        }
        setCurrent(SECTIONS.find((s) => inBand.has(s.id))?.id ?? null);
      },
      // A thin band across the middle of the window: whichever section crosses it is the one being read.
      { rootMargin: "-45% 0px -50% 0px" },
    );
    for (const s of SECTIONS) {
      const el = document.getElementById(s.id);
      if (el) observer.observe(el);
    }
    return () => observer.disconnect();
  }, []);

  return current;
}

/** "Product" in the top bar: a button that opens the app's pages as real links, each with a line on what it is for. */
function ProductMenu() {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  useDismiss(open, setOpen, root, button);

  return (
    <div ref={root} className="relative">
      <button
        ref={button}
        type="button"
        aria-expanded={open}
        aria-controls="landing-product"
        onClick={() => setOpen((v) => !v)}
        className={cx(navLinkCls, open ? navActiveCls : navIdleCls)}
      >
        Product
        <Icon name="chevron-down" className={cx("h-3.5 w-3.5 transition-transform duration-150 ease-out", open && "rotate-180")} />
      </button>
      {open && (
        <ul id="landing-product" className={cx("absolute left-0 top-full z-30 mt-3 w-[320px] origin-top-left animate-pop-in p-1.5", popoverCls)}>
          {APP_LINKS.map((link) => (
            <li key={link.href}>
              <Link
                href={link.href}
                className="flex items-start gap-3 rounded-md px-2.5 py-2 transition-colors hover:bg-ink/[0.07] focus-visible:[outline-offset:-2px] dark:hover:bg-ink/[0.1]"
              >
                <Icon name={link.icon} className="mt-0.5 h-4 w-4 text-secondary" />
                <span className="min-w-0">
                  <span className="block text-base font-medium leading-snug text-ink">{link.label}</span>
                  <span className="block text-xs leading-snug text-secondary">{link.hint}</span>
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/**
 * The top bar: the logo in the middle, this page's sections on its left, the product's pages and the way into the
 * app on its right, inside a hairline frame. The link for the section being read is tinted. Below 1024px the links
 * fold into a menu that opens under the bar, over the page. The bar stays at the top of the window and gains a
 * backing once the page has moved under it.
 */
function LandingNav() {
  const current = useCurrentSection();
  const [scrolled, setScrolled] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const barRef = useRef<HTMLDivElement>(null);
  const menuButtonRef = useRef<HTMLButtonElement>(null);
  useDismiss(menuOpen, setMenuOpen, barRef, menuButtonRef);

  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 8);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  const sectionLink = (s: Section) => (
    <a
      key={s.id}
      href={`#${s.id}`}
      onClick={(e) => jumpTo(e, s.id)}
      aria-current={current === s.id ? "location" : undefined}
      className={cx(navLinkCls, current === s.id ? navActiveCls : navIdleCls)}
    >
      {s.label}
    </a>
  );

  return (
    // A fixed height: the open menu hangs below the bar over the page instead of pushing the page down.
    <header className="sticky top-0 z-40 h-[70px] bg-canvas pt-3">
      <div
        ref={barRef}
        className={cx(
          // The same edges as the page's content (`container`): its side padding as margins, then its 1200px
          // content width, so the bar's edges line up exactly with where the text below begins and ends.
          "relative mx-5 max-w-[1200px] border transition-[background-color,border-color,box-shadow] duration-200 sm:mx-8 lg:mx-10 min-[1280px]:mx-auto",
          scrolled || menuOpen ? "border-ink/25 bg-canvas/95 shadow-[0_12px_30px_-20px_rgb(0_0_0/0.4)] backdrop-blur-md" : "border-ink/15 bg-canvas/60 backdrop-blur-sm",
        )}
      >
        <div className="flex h-14 items-center gap-2 px-2 sm:px-3 lg:grid lg:grid-cols-[1fr_auto_1fr]">
          <nav aria-label="On this page" className="hidden items-center justify-end gap-0.5 lg:flex">
            {SECTIONS.slice(0, 3).map(sectionLink)}
          </nav>
          <Link
            href="/"
            aria-label="Ledgerline home"
            onClick={(e) => {
              // Already on this page: go back to the top instead of loading it again.
              e.preventDefault();
              window.scrollTo({ top: 0, behavior: scrollBehavior() });
              window.history.replaceState(null, "", window.location.pathname);
            }}
            className={cx("flex items-center gap-2 rounded-md lg:justify-self-center lg:px-6", coarseTallCls)}
          >
            <LogoMark className="h-7 w-7" />
            <span className="font-display text-[21px] font-medium leading-none tracking-[-0.01em] max-[359px]:hidden">Ledgerline</span>
          </Link>
          <div className="ml-auto flex items-center gap-1 lg:ml-0">
            <nav aria-label="Product and questions" className="hidden items-center gap-0.5 lg:flex">
              <ProductMenu />
              {sectionLink(SECTIONS[3])}
            </nav>
            {/* On touch screens each control's touch area reaches 44px through an invisible edge (touchAreaCls), so
                the row keeps one visible height; the wider gap keeps those areas from overlapping. */}
            <div className="flex items-center gap-1.5 lg:ml-auto [@media(pointer:coarse)]:gap-3">
              <ThemeToggle compact />
              <Link href="/ask" className={cx(btn.frame, touchAreaCls)}>
                Open app
              </Link>
              <button
                ref={menuButtonRef}
                type="button"
                aria-label="Menu"
                aria-expanded={menuOpen}
                aria-controls="landing-menu"
                onClick={() => setMenuOpen((open) => !open)}
                className={cx(btn.icon, touchAreaCls, "lg:hidden")}
              >
                <Icon name={menuOpen ? "x" : "menu"} className="h-4 w-4" />
              </button>
            </div>
          </div>
        </div>

        {menuOpen && (
          <nav
            id="landing-menu"
            aria-label="Menu"
            className="grid max-h-[calc(100dvh-5.5rem)] animate-fade-in gap-x-6 gap-y-5 overflow-y-auto border-t border-border px-2 py-4 sm:grid-cols-2 lg:hidden"
          >
            <div>
              <p className={cx(eyebrow, "px-3")}>On this page</p>
              <ul className="mt-1.5">
                {SECTIONS.map((s) => (
                  <li key={s.id}>
                    <a
                      href={`#${s.id}`}
                      onClick={(e) => {
                        setMenuOpen(false);
                        jumpTo(e, s.id);
                      }}
                      className={menuRowCls}
                    >
                      {s.label}
                    </a>
                  </li>
                ))}
              </ul>
            </div>
            <div>
              <p className={cx(eyebrow, "px-3")}>Product</p>
              <ul className="mt-1.5">
                {APP_LINKS.map((link) => (
                  <li key={link.href}>
                    <Link href={link.href} className={menuRowCls}>
                      <Icon name={link.icon} className="h-4 w-4 text-secondary" />
                      {link.label}
                    </Link>
                  </li>
                ))}
              </ul>
            </div>
          </nav>
        )}
      </div>
    </header>
  );
}

/**
 * The product's front door at "/". It renders without the app shell (see AppShell).
 *
 * It is built around one interactive piece, the dot cloud (LandingCloud), rather than rows of cards: the top bar,
 * a headline, the cloud that answers example questions, a row of facts, three numbered steps, a ruled list of
 * reasons to trust the answers, the sources and models it works with, questions and answers, and a way in. The page
 * deliberately does not replay the app's own screens, show queries, use card-like panels, or add framing devices
 * such as crop marks.
 *
 * On a laptop the first screen holds the bar, the headline, the whole drawing and the questions under it: from
 * 1024px the headline runs on one line, and the drawing's height follows the window.
 *
 * Motion: ledger ruling is drawn across the hero and the headline rises in once on load (CSS, so it plays before
 * the script arrives), the cloud gathers once when it is scrolled to and then follows the pointer, facts count up
 * and sections reveal once. All of it is switched off for reduced motion, and none of it moves the layout.
 */
export function LandingView() {
  return (
    <div className="min-h-screen bg-canvas text-ink">
      <LandingNav />

      <main id="main" tabIndex={-1} className="focus:outline-none">
        <section className="relative isolate overflow-hidden">
          <div
            aria-hidden="true"
            // Behind the eyebrow and headline only: lower down the ruling would run through the question box.
            className="bg-ledger-lines pointer-events-none absolute inset-x-0 top-0 -z-10 h-[260px] animate-[wipe-right_1400ms_cubic-bezier(0.16,1,0.3,1)_backwards]"
          />
          <div className={cx(container, "pt-10 text-center sm:pt-12 lg:pt-8")}>
            {/* The entrance is quick on purpose: the headline and the question box are in place within about half a
                second. Only the drawing below takes its time. */}
            <p className={cx(eyebrow, "animate-rise [animation-duration:450ms]")}>Evidence-backed analytics</p>
            {/* Each line slides up from behind its own baseline; the padding keeps descenders from being clipped.
                The size follows the window so that "Check every number." always fits on one line, down to a
                320px phone. From 1024px the two lines sit side by side as one. */}
            <h1 className="mt-4 font-display text-[clamp(2rem,9.6vw,4.5rem)] font-[360] leading-[1.04] tracking-[-0.025em] text-ink lg:text-[60px] xl:text-[64px]">
              <span className="block overflow-hidden pb-[0.14em] lg:inline-block lg:align-bottom">
                <span className="block animate-line-up [animation-duration:600ms]">Ask your data.</span>
              </span>{" "}
              <span className="-mt-[0.14em] block overflow-hidden pb-[0.14em] lg:mt-0 lg:inline-block lg:align-bottom">
                {/* The promise in the display face's italic (loaded for this page only, in app/page.tsx). */}
                <span className="block animate-line-up italic [animation-delay:70ms] [animation-duration:600ms] [font-family:var(--font-display-italic),var(--font-display)]">
                  Check every number.
                </span>
              </span>
            </h1>
            <p className="mx-auto mt-4 max-w-[620px] animate-rise text-md leading-relaxed text-body [animation-delay:140ms] [animation-duration:500ms] [text-wrap:balance] sm:text-lg">
              Ledgerline answers questions about your business data in plain language, and shows the working behind every figure.
            </p>
            {/* The question box, its examples and the dot cloud they drive (LandingAsk). */}
            <div className="animate-rise [animation-delay:180ms] [animation-duration:500ms]">
              <LandingAsk />
            </div>
          </div>

          {/* Real sources, named plainly, where other sites put customer logos. */}
          <div className={cx(container, "pb-14 pt-8 sm:pb-20")}>
            <p className="flex flex-wrap items-center justify-center gap-x-5 gap-y-2.5 text-sm text-secondary">
              <span>Works with</span>
              {CONNECTOR_PICKS.slice(0, 6).map((c) => (
                <span key={c.id} className="inline-flex items-center gap-1.5 text-body">
                  <ConnectorLogo id={c.id} />
                  {c.label}
                </span>
              ))}
              <a href="#connectors" onClick={(e) => jumpTo(e, "connectors")} className={cx(btn.link, "text-sm")}>
                and {CONNECTORS.length - 6} more
              </a>
            </p>
          </div>
        </section>

        {/* Facts about the product, one per ruled column: a count, then what it counts. */}
        <section aria-label="Ledgerline in numbers" className="border-t border-border py-12 sm:py-16">
          <dl className={cx(container, "grid grid-cols-2 gap-x-8 gap-y-10 lg:grid-cols-4")}>
            {FACTS.map((fact, i) => (
              <Reveal key={fact.label} delay={i * 90} className="flex flex-col-reverse">
                <dt className="mt-2 text-sm leading-snug text-secondary">{fact.label}</dt>
                <dd className="border-t border-ink/40 pt-4 font-display text-[44px] font-[360] leading-none tracking-[-0.02em] text-ink tabular-nums sm:text-[56px]">
                  <Counted to={fact.value} />
                </dd>
              </Reveal>
            ))}
          </dl>
        </section>

        <section id="how" tabIndex={-1} aria-labelledby="how-title" className={sectionCls}>
          <div className={container}>
            <Reveal>
              <p className={eyebrow}>How it works</p>
              <h2 id="how-title" className={cx(sectionTitle, "mt-3 max-w-[18ch]")}>
                From raw tables to an answer you can check
              </h2>
            </Reveal>
            {/* One path from your data to a checked answer, with the hero's dots streaming along it as you scroll. */}
            <LandingPath />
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
          {/* Heading on the left, names on the right: the same two columns as "Why trust it" and the questions. */}
          <div className={cx(container, "grid gap-x-16 gap-y-8 lg:grid-cols-[minmax(0,4fr)_minmax(0,7fr)]")}>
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
            <div>
              {/* Names in a flowing line rather than a wall of tiles. */}
              <Reveal delay={80}>
                <ul className="flex flex-wrap gap-x-7 gap-y-4 lg:pt-1">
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

              <Reveal className="mt-10 border-t border-border pt-8">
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
          </div>
        </section>

        <section id="faq" tabIndex={-1} aria-labelledby="faq-title" className={sectionCls}>
          <div className={cx(container, "grid gap-x-16 gap-y-8 lg:grid-cols-[minmax(0,4fr)_minmax(0,7fr)]")}>
            <Reveal>
              <p className={eyebrow}>Questions</p>
              <h2 id="faq-title" className={cx(sectionTitle, "mt-3")}>
                Asked before the first question
              </h2>
            </Reveal>
            {/* Native disclosure elements: they open with a click, a tap, Enter or Space, and need no script. */}
            <div>
              {QUESTIONS.map((item) => (
                <details key={item.q} className="group border-t border-border last:border-b">
                  <summary className="flex cursor-pointer list-none items-center justify-between gap-4 py-5 text-[17px] font-semibold leading-snug text-ink [&::-webkit-details-marker]:hidden">
                    {item.q}
                    <Icon name="plus" className="h-4 w-4 text-secondary transition-transform duration-200 ease-out group-open:rotate-45" />
                  </summary>
                  <p className="animate-fade-in pb-6 pr-10 text-md leading-relaxed text-body">{item.a}</p>
                </details>
              ))}
            </div>
          </div>
        </section>

        <section aria-labelledby="start-title" className="border-t border-border py-16 sm:py-24">
          <div className={container}>
            {/* Inverted (ink) in light mode. In dark mode an inverted band is a near-white slab that outshines the
                hero, so there it is a raised surface with a hairline edge instead. */}
            <Reveal className="flex flex-col items-start gap-8 rounded-xl bg-ink px-6 py-12 text-canvas sm:px-12 sm:py-16 lg:flex-row lg:items-center lg:justify-between dark:bg-surface dark:text-ink dark:ring-1 dark:ring-inset dark:ring-border">
              <div>
                <h2 id="start-title" className="font-display text-[30px] font-[360] leading-[1.15] tracking-[-0.02em] sm:text-[40px]">
                  Ask your first question.
                </h2>
                <p className="mt-3 max-w-[520px] text-md leading-relaxed text-canvas/75 dark:text-body">
                  Ledgerline runs on your own machine. Upload a file or connect a database, and ask in plain language.
                </p>
              </div>
              <div className="flex flex-wrap gap-3 lg:shrink-0">
                {/* Same words as the hero's main button: one action, one name. */}
                <Link href="/ask" className={cx(btnLg.onInk, "group")}>
                  Ask a question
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
        <div className={cx(container, "grid gap-10 py-12 sm:grid-cols-[minmax(0,2fr)_minmax(0,1fr)_minmax(0,1fr)]")}>
          <div>
            <span className="flex items-center gap-2">
              <LogoMark className="h-6 w-6" />
              <span className="font-display text-[19px] font-medium leading-none tracking-[-0.01em]">Ledgerline</span>
            </span>
            <p className="mt-3 max-w-[320px] text-sm leading-relaxed text-secondary">
              Local, evidence-backed analytics. Ask in plain language, and check every number it gives you.
            </p>
          </div>
          <nav aria-label="App pages">
            <p className={eyebrow}>Product</p>
            <ul className={footListCls}>
              {APP_LINKS.map((link) => (
                <li key={link.href}>
                  <Link href={link.href} className={footLinkCls}>
                    {link.label}
                  </Link>
                </li>
              ))}
            </ul>
          </nav>
          <nav aria-label="Sections of this page">
            <p className={eyebrow}>On this page</p>
            <ul className={footListCls}>
              {SECTIONS.map((s) => (
                <li key={s.id}>
                  <a href={`#${s.id}`} onClick={(e) => jumpTo(e, s.id)} className={footLinkCls}>
                    {s.label}
                  </a>
                </li>
              ))}
            </ul>
          </nav>
        </div>
        <div className="border-t border-border">
          <p className={cx(container, "py-6 text-xs text-secondary")}>Runs on your machine. No account needed.</p>
        </div>
      </footer>
    </div>
  );
}
