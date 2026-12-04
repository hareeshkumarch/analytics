"use client";

import React, { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { ConnectorLogo, ProviderLogo } from "@/components/ConnectorLogo";
import { Icon, type IconName } from "@/components/Icon";
import { LogoMark, Wordmark } from "@/components/Logo";
import { ThemeToggle } from "@/components/ThemeToggle";
import { btn, btnLg, coarseTallCls, cx, navActiveCls, popoverCls } from "@/components/ui";
import { LandingAsk } from "@/features/landing/LandingAsk";
import { LandingPath } from "@/features/landing/LandingPath";
import { Reveal, prefersReducedMotion, useInViewOnce, useIsoLayoutEffect } from "@/features/landing/motion";
import { scrollBehavior } from "@/lib/motion";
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
  { href: "/settings", label: "Settings", hint: "Your AI key and how answers are made", icon: "sliders" },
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

const START_LINKS = [
  { href: "/settings#providers", label: "Add an AI key" },
  { href: "/data", label: "Try the sample data" },
  { href: "/data", label: "Upload a file" },
];

/** Figures about the product itself, each counted from this code, never an estimate. */
const FACTS = [
  { value: CONNECTORS.length, label: "sources you can connect" },
  { value: PROVIDERS.length, label: "AI providers to choose from" },
];

const FEATURES: { icon: IconName; title: string; body: string }[] = [
  { icon: "search", title: "Every figure has a source", body: "Click a number in an answer to see the rows it came from and how it was worked out." },
  {
    icon: "database",
    title: "The AI can't invent a calculation",
    body: "It never writes a query of its own. Each calculation it asks for is checked against your data's structure before it runs.",
  },
  {
    icon: "check",
    title: "Checked before you read it",
    body: "Figures are matched against the rows they cite before the answer is shown. Anything that doesn't match is flagged, and limitations are listed in plain words.",
  },
  {
    icon: "gauge",
    title: "Questions stay within a budget",
    body: "A question stops at a limit on model calls and time, and at a cost cap if you set one. Usage shows what each question and model cost.",
  },
];

const QUESTIONS = [
  { q: "Where does Stitch run?", a: "Locally. The app listens on localhost only, so other computers can't reach it." },
  {
    q: "Does it change my data?",
    a: "No. It reads a source only when you import it, and answers from that copy. Changes made to the source later show up when you import it again.",
  },
  {
    q: "How do I know a number is right?",
    a: "Open a figure to see its rows and the calculation behind it. Each answer also says how far it was checked (Verified, Partly verified or Needs review) and lists anything that couldn't be checked.",
  },
  {
    q: "Which models can I use?",
    a: "OpenAI, Anthropic, Gemini, Groq, xAI, Kimi and NVIDIA NIM. Add your own key in Settings, and choose whether answers favour cost, speed or quality; if a model fails, another takes over.",
  },
  {
    q: "What does a question cost?",
    a: "You pay your AI provider directly, at their prices. Deep questions add a cross-check and a review step, so they make more model calls and cost more; set a cost cap per question in Settings and a question stops before it would go over.",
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
const sectionTitle = "font-display text-[30px] font-[360] leading-[1.15] tracking-[-0.02em] text-ink [text-wrap:balance] sm:text-[40px]";
// scroll-mt clears the top bar, which stays in the window, when a section is jumped to.
const sectionCls = "scroll-mt-20 py-16 focus:outline-none sm:py-20";
/** Beside a section's list, its heading stays in view while the list scrolls past (from 1024px). */
const stickyHeadCls = "lg:sticky lg:top-28 lg:self-start";
/** A link in the top bar. Its colour comes from `barLinkIdleCls` or, for the section being read, `navActiveCls`. */
const navLinkCls =
  "inline-flex min-h-[32px] shrink-0 select-none items-center gap-1.5 rounded-md px-3 text-base font-medium transition-colors duration-100";
const barLinkIdleCls = "text-body hover:bg-ink/[0.07] hover:text-ink dark:hover:bg-ink/[0.1]";
/** A row of the menu that replaces the bar's links on narrow screens: thumb height. */
const menuRowCls = "flex min-h-[44px] items-center gap-3 rounded-md px-3 text-md text-ink transition-colors hover:bg-ink/[0.07] dark:hover:bg-ink/[0.1]";
/** A footer link. On touch screens it becomes a 44px row, and its list drops the gap that rows that tall don't need. */
const footLinkCls = `rounded-sm text-body underline-offset-4 transition-colors hover:text-ink hover:underline [@media(pointer:coarse)]:inline-flex [@media(pointer:coarse)]:min-w-11 [@media(pointer:coarse)]:items-center ${coarseTallCls}`;
const footListCls = "mt-3 space-y-2 text-sm [@media(pointer:coarse)]:mt-1 [@media(pointer:coarse)]:space-y-0";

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
  return <Icon name="arrow-up" className="h-4 w-4 rotate-90" />;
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
        className={cx(navLinkCls, open ? navActiveCls : barLinkIdleCls)}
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
 * The top bar: the logo in the middle, this page's sections from its left end, and the product's pages followed by the
 * way into the app at its right end, inside a hairline frame. The link for the section being read is tinted. Below 1024px the links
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
      className={cx(navLinkCls, current === s.id ? navActiveCls : barLinkIdleCls)}
    >
      {s.label}
    </a>
  );

  return (
    <>
      {/* Under the open menu the page dims, so the menu reads as a layer over it (a press on it closes the menu). */}
      {menuOpen && <div aria-hidden="true" className="fixed inset-0 z-30 animate-fade-in bg-black/30 lg:hidden" />}
      {/* A fixed height: the open menu hangs below the bar over the page instead of pushing the page down. The strip
          behind the bar is the page colour, translucent and blurred, so over the grey band it tints rather than slabs. */}
      <header className="sticky top-0 z-40 h-[70px] bg-canvas/85 pt-3 backdrop-blur-md">
        <div
          ref={barRef}
          className={cx(
            // The same edges as the page's content (`container`): its side padding as margins, then its 1200px
            // content width, so the bar's edges line up exactly with where the text below begins and ends.
            "relative mx-5 max-w-[1200px] border transition-[background-color,border-color,box-shadow] duration-200 sm:mx-8 lg:mx-10 min-[1280px]:mx-auto",
            scrolled || menuOpen ? "border-ink/25 bg-canvas/95 shadow-[0_12px_30px_-20px_rgb(0_0_0/0.4)] backdrop-blur-md" : "border-ink/15 bg-canvas/60 backdrop-blur-sm",
          )}
        >
          {/* From 1024px the right inset matches the first link's text inset on the left (its own padding plus this). */}
          <div className="flex h-14 items-center gap-2 px-2 sm:px-3 lg:grid lg:grid-cols-[1fr_auto_1fr] lg:pr-6">
            <nav aria-label="On this page" className="hidden items-center justify-start gap-0.5 lg:flex">
              {SECTIONS.slice(0, 3).map(sectionLink)}
            </nav>
            <Link
              href="/"
              aria-label="Stitch home"
              onClick={(e) => {
                // Already on this page: go back to the top instead of loading it again.
                e.preventDefault();
                window.scrollTo({ top: 0, behavior: scrollBehavior() });
                window.history.replaceState(null, "", window.location.pathname);
              }}
              className={cx("flex items-center gap-2 rounded-md lg:justify-self-center lg:px-6", coarseTallCls)}
            >
              <LogoMark className="h-7 w-7" />
              <Wordmark className="text-2xl max-[359px]:hidden" />
            </Link>
            <div className="ml-auto flex items-center gap-1 lg:ml-0">
              <nav aria-label="Product and questions" className="hidden items-center gap-0.5 lg:ml-auto lg:flex">
                <ProductMenu />
                {sectionLink(SECTIONS[3])}
              </nav>
              {/* On touch screens the buttons and the theme icon grow to 44px; the wider gap keeps them apart. */}
              <div className="flex items-center gap-1.5 lg:ml-2 [@media(pointer:coarse)]:gap-3">
                <ThemeToggle compact />
                <Link href="/ask" className={btn.secondary}>
                  Open app
                </Link>
                <button
                  ref={menuButtonRef}
                  type="button"
                  aria-label="Menu"
                  aria-expanded={menuOpen}
                  aria-controls="landing-menu"
                  onClick={() => setMenuOpen((open) => !open)}
                  className={cx(btn.icon, "lg:hidden")}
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
    </>
  );
}

/**
 * The product's front door at "/". It renders without the app shell (see AppShell).
 *
 * It is built around one interactive piece, the dot cloud (LandingCloud), rather than rows of cards: the top bar,
 * a headline, the cloud that answers example questions, two facts and a promise, the path from data to a checked
 * answer (with its working), a ruled list of reasons to trust the answers, the sources and models it works with, questions and answers, and a way in. The page
 * deliberately does not replay the app's own screens, show queries, use card-like panels, or add framing devices
 * such as crop marks.
 *
 * On a laptop the first screen holds the bar, the headline, the whole drawing and the questions under it: from
 * 1024px the headline runs on one line, and the drawing's height follows the window.
 *
 * Motion: the headline rises in once on load (CSS, so it plays before the script arrives), the cloud gathers once
 * when it is scrolled to and then moves only when clicked or dragged, facts count up, the path streams while it is
 * scrolled and then rests, and sections reveal once. All of it is switched off for reduced motion, and none of it moves the layout.
 */
export function LandingView() {
  return (
    <div className="min-h-screen bg-canvas text-ink">
      <LandingNav />

      <main id="main" tabIndex={-1} className="focus:outline-none">
        <section className="relative isolate overflow-hidden">
          {/* Under 753px of window height the hero fills the window, so the "Works with" row starts below the fold, never cut. */}
          <div className={cx(container, "pt-10 text-center sm:pt-12 lg:pt-8 lg:[@media(max-height:752px)]:min-h-[calc(100svh-70px)]")}>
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
            <p className="mx-auto mt-4 max-w-[620px] animate-rise text-md leading-relaxed text-body [animation-delay:140ms] [animation-duration:500ms] [text-wrap:balance] sm:text-[18px] sm:leading-7">
              Stitch answers questions about your business data in plain language, and shows the working behind every figure.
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
              {/* The number of sources is given once, in the facts below. */}
              <a href="#connectors" onClick={(e) => jumpTo(e, "connectors")} className={cx(btn.link, "text-sm")}>
                and more
              </a>
            </p>
          </div>
        </section>

        {/* Two counts about the product, then what it promises about your data, in words rather than as "1" and "0".
            Each cell carries its own rule, so the rules line up however the labels wrap. */}
        <section aria-label="Stitch in numbers" className="py-12 sm:py-16">
          <div className={cx(container, "grid gap-x-8 gap-y-10 lg:grid-cols-4")}>
            <dl className="grid grid-cols-2 gap-x-8 lg:col-span-2">
              {FACTS.map((fact, i) => (
                <Reveal key={fact.label} delay={i * 90} className="flex flex-col-reverse justify-end border-t border-ink/40 pt-4">
                  <dt className="mt-2 text-sm leading-snug text-secondary">{fact.label}</dt>
                  <dd className="font-display text-[44px] font-[360] leading-none tracking-[-0.02em] text-ink tabular-nums sm:text-[56px]">
                    <Counted to={fact.value} />
                  </dd>
                </Reveal>
              ))}
            </dl>
            <Reveal delay={180} className="border-t border-ink/40 pt-4 lg:col-span-2">
              <p className="font-display text-title font-[360] leading-[1.2] tracking-[-0.015em] text-ink [text-wrap:balance] sm:text-title-lg">
                It runs on your own machine, and there is no account to create.
              </p>
            </Reveal>
          </div>
        </section>

        <section id="how" tabIndex={-1} aria-labelledby="how-title" className={cx(sectionCls, "bg-panel")}>
          <div className={container}>
            <Reveal>
              <h2 id="how-title" className={cx(sectionTitle, "max-w-[18ch]")}>
                From raw tables to an answer you can check
              </h2>
            </Reveal>
            {/* One path from your data to a checked answer, with the hero's dots streaming along it as you scroll. */}
            <LandingPath />
          </div>
        </section>

        {/* The three sections after "How it works" each have their own shape: four reasons in the facts' columns, then
            sources beside their heading, then questions in one reading column. */}
        <section id="trust" tabIndex={-1} aria-labelledby="trust-title" className={sectionCls}>
          <div className={container}>
            <Reveal>
              <h2 id="trust-title" className={cx(sectionTitle, "max-w-[20ch]")}>
                Built so you never have to take a number on faith
              </h2>
            </Reveal>
            {/* Each reason under its own rule, like the facts above: no cards. */}
            <ul className="mt-10 grid gap-x-8 gap-y-10 sm:grid-cols-2 lg:mt-12 xl:grid-cols-4">
              {FEATURES.map((feature, i) => (
                <li key={feature.title} className="border-t border-ink/40 pt-4">
                  <Reveal delay={i * 70}>
                    <Icon name={feature.icon} className="h-4 w-4 text-secondary" />
                    <h3 className="mt-3 text-lg font-semibold leading-snug text-ink">{feature.title}</h3>
                    <p className="mt-2 text-md leading-relaxed text-body">{feature.body}</p>
                  </Reveal>
                </li>
              ))}
            </ul>
          </div>
        </section>

        <section id="connectors" tabIndex={-1} aria-labelledby="connectors-title" className={sectionCls}>
          {/* Heading on the left half, which stays in view, and the sources on the right half, on the facts' columns. */}
          <div className={cx(container, "grid gap-x-8 gap-y-8 lg:grid-cols-2")}>
            <Reveal className={stickyHeadCls}>
              <h2 id="connectors-title" className={cx(sectionTitle, "max-w-[16ch]")}>
                Bring the data you already have
              </h2>
            </Reveal>
            <div>
              {/* Names in a flowing line rather than a wall of tiles. */}
              <Reveal delay={80}>
                <p className="max-w-[560px] text-md leading-relaxed text-body lg:pt-2">
                  Files, databases, warehouses and business apps. Import one in a few steps, and import it again whenever its data changes.
                </p>
                <ul className="mt-6 flex flex-wrap gap-x-7 gap-y-4">
                  {CONNECTOR_PICKS.map((c) => (
                    <li key={c.id} className="flex items-center gap-2.5 text-base text-ink">
                      <ConnectorLogo id={c.id} />
                      {c.label}
                    </li>
                  ))}
                </ul>
                <Link href="/data" className={cx(btnLg.secondary, "mt-9")}>
                  See the full list
                  <Arrow />
                </Link>
              </Reveal>

              <Reveal className="mt-10 border-t border-border pt-8">
                <p className="max-w-prose text-sm text-secondary">
                  Answers are written by an AI provider you choose. You add your own key from one of them in Settings, and pay them directly.
                </p>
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
          <div className={container}>
            <Reveal>
              <h2 id="faq-title" className={sectionTitle}>
                Asked before the first question
              </h2>
            </Reveal>
            {/* Native disclosure elements: they open with a click, a tap, Enter or Space, and need no script. Three
                quarters of the width, so an answer reads at a comfortable length. */}
            <div className="mt-10 lg:w-3/4">
              {QUESTIONS.map((item) => (
                <details key={item.q} className="group border-t border-border last:border-b">
                  <summary className="flex cursor-pointer list-none items-center justify-between gap-4 py-5 text-lg font-semibold leading-snug text-ink [&::-webkit-details-marker]:hidden">
                    {item.q}
                    <Icon name="plus" className="h-4 w-4 text-secondary transition-transform duration-200 ease-out group-open:rotate-45" />
                  </summary>
                  <p className="max-w-[62ch] animate-fade-in pb-6 pr-10 text-md leading-relaxed text-body">{item.a}</p>
                </details>
              ))}
            </div>
          </div>
        </section>

        <section aria-labelledby="start-title" className="py-16 sm:py-24">
          <div className={container}>
            {/* Inverted (ink) in light mode. In dark mode an inverted band is a near-white slab that outshines the
                hero, so there it is a raised surface with a hairline edge instead. */}
            <Reveal className="flex flex-col items-start gap-8 rounded-xl bg-ink px-6 py-12 text-canvas sm:px-12 sm:py-16 lg:flex-row lg:items-center lg:justify-between dark:bg-popover dark:text-ink dark:ring-1 dark:ring-inset dark:ring-ink/15">
              <div>
                <h2 id="start-title" className="font-display text-[30px] font-[360] leading-[1.15] tracking-[-0.02em] sm:text-[40px]">
                  Ask your first question.
                </h2>
                <p className="mt-3 max-w-[520px] text-md leading-relaxed text-canvas/75 dark:text-body">
                  All it needs is a key from an AI provider you choose. Upload a file or connect a database, and ask in plain language.
                </p>
              </div>
              <div className="flex flex-wrap gap-3 lg:shrink-0">
                {/* Same words as the hero's main button: one action, one name. */}
                <Link href="/ask" className={btnLg.onInk}>
                  Ask a question
                  <Arrow />
                </Link>
                <Link href="/data" className={btnLg.onInkSecondary}>
                  Add your data
                </Link>
              </div>
            </Reveal>
          </div>
        </section>
      </main>

      {/* Four columns on the facts' grid: the name, then the first steps, the app's pages and this page's sections. */}
      <footer className="border-t border-border">
        <div className={cx(container, "grid gap-x-8 gap-y-10 py-12 sm:grid-cols-2 lg:grid-cols-4")}>
          <div>
            <span className="flex items-center gap-2">
              <LogoMark className="h-6 w-6" />
              <Wordmark />
            </span>
            <p className="mt-3 max-w-[320px] text-sm leading-relaxed text-secondary">
              Evidence-backed analytics: ask in plain language, and see where each number comes from.
            </p>
          </div>
          <nav aria-label="Get started">
            <p className={eyebrow}>Get started</p>
            <ul className={footListCls}>
              {START_LINKS.map((link) => (
                <li key={link.href}>
                  <Link href={link.href} className={footLinkCls}>
                    {link.label}
                  </Link>
                </li>
              ))}
            </ul>
          </nav>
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
      </footer>
    </div>
  );
}
