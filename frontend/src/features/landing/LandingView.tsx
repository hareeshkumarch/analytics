import React from "react";
import Link from "next/link";
import { OutcomeBadge } from "@/components/AnswerVerification";
import { ConnectorLogo, ProviderLogo } from "@/components/ConnectorLogo";
import { Icon, type IconName } from "@/components/Icon";
import { LogoMark, Wordmark } from "@/components/Logo";
import { btnLg, coarseTallCls, cx } from "@/components/styles";
import { AnswerPreview } from "@/features/landing/AnswerPreview";
import { APP_LINKS, CONNECTOR_PICKS, PROVIDERS, QUESTIONS, REPO_URL, SECTIONS, container } from "@/features/landing/content";
import { EXAMPLES } from "@/features/landing/figures";
import { GetStarted } from "@/features/landing/GetStarted";
import { HeroTrace } from "@/features/landing/HeroTrace";
import { LandingAsk } from "@/features/landing/LandingAsk";
import { LandingNav } from "@/features/landing/LandingNav";
import { CONNECTORS } from "@/lib/connectors";
import { providerLabel } from "@/lib/names";
import pkg from "../../../package.json";

const eyebrow = "text-sm font-medium text-secondary";
const h2Cls = "mt-3 text-[30px] font-[650] leading-[1.1] tracking-[-0.03em] text-ink [text-wrap:balance] sm:text-[40px]";
const leadCls = "mt-4 max-w-[600px] text-md leading-relaxed text-body sm:text-lg";
const sectionCls = "scroll-mt-16 py-20 focus:outline-none sm:py-24";
const cardCls = "rounded-xl border border-border bg-surface";
const visualCls = "rounded-lg border border-border bg-canvas p-4 dark:bg-sidebar";
const dotGrid = "bg-[radial-gradient(rgb(var(--pattern-dot))_1px,transparent_1px)] [background-size:22px_22px]";
const footLinkCls = `rounded-sm text-body underline-offset-4 transition-colors hover:text-ink hover:underline [@media(pointer:coarse)]:inline-flex [@media(pointer:coarse)]:items-center ${coarseTallCls}`;
const footListCls = "mt-3 space-y-2 text-sm [@media(pointer:coarse)]:mt-1 [@media(pointer:coarse)]:space-y-0";

function SectionHead({ id, kicker, title, lead }: { id: string; kicker: string; title: string; lead?: string }) {
  return (
    <div className="max-w-[720px]">
      <p className={eyebrow}>{kicker}</p>
      <h2 id={id} className={h2Cls}>
        {title}
      </h2>
      {lead && <p className={leadCls}>{lead}</p>}
    </div>
  );
}

function Check({ children, tone = "ok" }: { children: React.ReactNode; tone?: "ok" | "muted" }) {
  return (
    <li className="flex items-start gap-2 text-sm leading-snug text-body">
      <Icon name="check" className={cx("mt-0.5 h-4 w-4 shrink-0", tone === "ok" ? "text-ok" : "text-secondary")} />
      {children}
    </li>
  );
}

const STEPS: { title: string; body: string; visual: React.ReactNode }[] = [
  {
    title: "Connect your data",
    body: "Upload a file or connect a database, warehouse or app. Stitch imports a read-only copy and answers from it.",
    visual: (
      <ul className="grid grid-cols-3 gap-2" aria-hidden="true">
        {CONNECTOR_PICKS.slice(0, 6).map((c) => (
          <li key={c.id} className="flex flex-col items-center gap-1.5 rounded-md border border-border bg-surface px-1 py-2.5 text-center text-2xs text-body">
            <ConnectorLogo id={c.id} />
            <span className="w-full truncate">{c.label.split(",")[0]}</span>
          </li>
        ))}
      </ul>
    ),
  },
  {
    title: "Approve what the numbers mean",
    body: "Check how revenue, orders and refunds are counted, once. Every answer after that counts them the same way.",
    visual: (
      <div aria-hidden="true" className="rounded-md border border-border bg-surface p-3.5">
        <div className="flex items-center justify-between gap-2">
          <p className="text-base font-semibold text-ink">Net sales</p>
          <span className="inline-flex min-h-[22px] items-center gap-1.5 rounded-full bg-ok-soft px-2 text-2xs font-medium text-ok">
            <span className="h-1.5 w-1.5 rounded-full bg-ok-dot" />
            Approved
          </span>
        </div>
        <p className="mt-1 text-xs text-secondary">Paid orders minus refunds</p>
        <ul className="mt-3 space-y-1.5 border-t border-border pt-3">
          <Check>Each order counted once</Check>
          <Check>Cancelled orders left out</Check>
          <Check>Amounts in INR</Check>
        </ul>
      </div>
    ),
  },
  {
    title: "Ask, and check the answer",
    body: "Ask in plain words. Each figure in the answer opens to the rows it came from and the calculation behind it.",
    visual: (
      <div aria-hidden="true" className="rounded-md border border-border bg-surface p-3.5">
        <p className="ml-auto w-fit rounded-md bg-bubble px-2.5 py-1 text-xs text-ink">Net sales in October?</p>
        <div className="mt-3 flex items-end justify-between gap-2">
          <p className="text-[28px] font-semibold leading-none tracking-[-0.03em] text-ink tabular-nums">₹3,000</p>
          <OutcomeBadge outcome="success" />
        </div>
        <p className="mt-3 flex items-center gap-1.5 border-t border-border pt-3 text-xs text-secondary">
          <Icon name="database" className="h-3.5 w-3.5" />
          From 6 source rows
        </p>
      </div>
    ),
  },
];

const OUTCOME_NOTES: { outcome: string; note: string }[] = [
  { outcome: "success", note: "Every figure matches its rows" },
  { outcome: "partial_success", note: "Some checks couldn't run, and it says which" },
  { outcome: "needs_review", note: "Something didn't match, so look before you use it" },
];

function TrustCard({ icon, title, body, className, children }: { icon: IconName; title: string; body: string; className?: string; children: React.ReactNode }) {
  return (
    <li className={cx(cardCls, "flex flex-col p-6 sm:p-7", className)}>
      <span className="grid h-9 w-9 place-items-center rounded-lg bg-ink/[0.05] text-ink dark:bg-ink/[0.1]">
        <Icon name={icon} className="h-4 w-4" />
      </span>
      <h3 className="mt-5 text-xl font-semibold tracking-[-0.01em] text-ink">{title}</h3>
      <p className="mt-2 max-w-[52ch] text-base leading-relaxed text-body">{body}</p>
      <div className="mt-6 flex-1">{children}</div>
    </li>
  );
}

function SourceTrace() {
  const example = EXAMPLES[0];
  const rows = example.tables.flatMap((t) => t.rows.map((r) => ({ ...r, table: t.name }))).filter((r) => r.line);
  return (
    <div aria-hidden="true" className={cx(visualCls, "grid gap-4 sm:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)] sm:items-start")}>
      <p className="text-md leading-relaxed text-body">
        Net sales in October were{" "}
        <span className="rounded-sm bg-data-1/[0.12] px-1 font-semibold text-ink underline decoration-data-1 decoration-2 underline-offset-4">
          {example.figure}
        </span>{" "}
        after ₹3,500 of refunds. A repeated order row was counted once, and one cancelled order was left out.
      </p>
      <div className="rounded-md border border-border bg-surface shadow-pop">
        <p className="flex items-center justify-between border-b border-border px-3 py-2 text-xs">
          <span className="font-medium text-ink">{example.figure} comes from</span>
          <span className="text-secondary">{rows.length} rows</span>
        </p>
        <ul className="py-1">
          {rows.map((r, i) => (
            <li key={`${r.id}-${i}`} className="grid grid-cols-[4.5rem_minmax(0,1fr)_auto] gap-2 px-3 py-1 text-xs text-body">
              <span className="font-mono text-secondary">{r.table}</span>
              <span className="font-mono text-ink">{r.id}</span>
              <span className="tabular-nums text-ink">{r.line === "refunds" ? `−${r.amount}` : r.amount}</span>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

/**
 * The product's front door at "/", without the app shell (see AppShell). A Server Component: only the bar, the
 * question box, the answer preview and the setup steps run in the browser.
 */
export function LandingView() {
  return (
    <div className="min-h-screen bg-canvas text-ink">
      <LandingNav />

      <main id="main" tabIndex={-1} className="focus:outline-none">
        <section className="relative isolate overflow-hidden">
          <div aria-hidden="true" className={cx("absolute inset-0 -z-10 [mask-image:radial-gradient(ellipse_65%_55%_at_50%_30%,black,transparent)]", dotGrid)} />
          <div className={cx(container, "flex flex-col items-center pb-16 pt-12 text-center sm:pt-14 lg:pb-24")}>
            <div className="flex w-full animate-rise flex-col items-center [animation-duration:500ms]">
              <p className="inline-flex items-center gap-2 rounded-full border border-border bg-surface px-3 py-1 text-xs font-medium text-body">
                <span aria-hidden="true" className="h-1.5 w-1.5 rounded-full bg-ok-dot" />
                Early release · runs on your own machine
              </p>
              <h1 className="mt-6 text-[clamp(2rem,5.2vw,3.75rem)] font-[680] leading-[1.02] tracking-[-0.04em] text-ink">
                Ask your data. <span className="text-secondary">Check every number.</span>
              </h1>
            </div>
            <div className="mt-8 w-full sm:mt-10">
              <HeroTrace />
            </div>
            <div className="mt-12 flex w-full animate-rise flex-col items-center [animation-delay:500ms]">
              <p className="max-w-[580px] text-md leading-relaxed text-body [text-wrap:balance] sm:text-lg">
                Stitch answers questions about your business data in plain language, and links every figure to the rows it came from.
              </p>
              <div className="mt-7 flex w-full justify-center text-left">
                <LandingAsk />
              </div>
              <ul className="mt-6 flex flex-wrap justify-center gap-x-5 gap-y-2">
                <Check tone="muted">No account to create</Check>
                <Check tone="muted">Your data stays local</Check>
                <Check tone="muted">Bring your own AI key</Check>
              </ul>
            </div>
          </div>
        </section>

        <section aria-label="Works with" className="border-y border-border bg-sidebar">
          <div className={cx(container, "flex flex-wrap items-center justify-center gap-x-8 gap-y-4 py-7")}>
            <span className="text-sm text-secondary">Works with</span>
            {CONNECTOR_PICKS.slice(0, 7).map((c) => (
              <span key={c.id} className="inline-flex items-center gap-2 text-sm font-medium text-body">
                <ConnectorLogo id={c.id} />
                {c.label}
              </span>
            ))}
          </div>
        </section>

        <section aria-labelledby="try-title" className={sectionCls}>
          <div className={container}>
            <SectionHead
              id="try-title"
              kicker="Try it"
              title="Press any line to see the rows behind it"
              lead="Switch between the examples, or press a line of the working to light up the rows it adds up."
            />
            <div className="mt-12">
              <AnswerPreview />
            </div>
          </div>
        </section>

        <section id="how" tabIndex={-1} aria-labelledby="how-title" className={sectionCls}>
          <div className={container}>
            <SectionHead
              id="how-title"
              kicker="How it works"
              title="From raw tables to an answer you can check"
              lead="Three steps, and the second one happens once. After that, every question is counted the same way."
            />
            <ol className="mt-12 grid gap-4 md:grid-cols-3">
              {STEPS.map((step, i) => (
                <li key={step.title} className={cx(cardCls, "flex flex-col p-2")}>
                  <div className={cx(visualCls, "flex min-h-[188px] flex-col justify-center")}>{step.visual}</div>
                  <div className="px-4 pb-5 pt-5">
                    <p className="font-mono text-xs text-secondary">0{i + 1}</p>
                    <h3 className="mt-2 text-xl font-semibold tracking-[-0.01em] text-ink">{step.title}</h3>
                    <p className="mt-2 text-base leading-relaxed text-body">{step.body}</p>
                  </div>
                </li>
              ))}
            </ol>
          </div>
        </section>

        <section id="trust" tabIndex={-1} aria-labelledby="trust-title" className={cx(sectionCls, "border-y border-border bg-sidebar")}>
          <div className={container}>
            <SectionHead id="trust-title" kicker="Why trust it" title="Built so you never take a number on faith" />
            <ul className="mt-12 grid gap-4 lg:grid-cols-3">
              <TrustCard
                className="lg:col-span-2"
                icon="search"
                title="Every figure has a source"
                body="Click a number in an answer to see the rows it came from and how they add up, including the rows that were left out and why."
              >
                <SourceTrace />
              </TrustCard>
              <TrustCard icon="check" title="Checked before you read it" body="Figures are matched against the rows they cite before the answer is shown.">
                <ul className="space-y-3">
                  {OUTCOME_NOTES.map((o) => (
                    <li key={o.outcome} className="flex flex-col items-start gap-1.5">
                      <OutcomeBadge outcome={o.outcome} />
                      <span className="text-sm text-body">{o.note}</span>
                    </li>
                  ))}
                </ul>
              </TrustCard>
              <TrustCard icon="database" title="The AI can't invent a calculation" body="It never writes a query of its own. It proposes a plan, and Stitch checks it against your data before anything runs.">
                <ul className="space-y-2">
                  <Check>Only your approved definitions</Check>
                  <Check>Every column checked against your data</Check>
                  <Check>Read-only, so nothing is changed</Check>
                </ul>
              </TrustCard>
              <TrustCard icon="gauge" title="Questions stay within a budget" body="A question stops at a limit on model calls and time, and at a cost cap if you set one.">
                <ul className="space-y-2">
                  <Check>Cost of every question on the Usage page</Check>
                  <Check>200 questions and $25 a day by default</Check>
                  <Check>Another model takes over if one fails</Check>
                </ul>
              </TrustCard>
              <TrustCard icon="eye" title="What leaves your machine" body="Answers are written by the AI provider you choose. Here is what it sees.">
                <dl className="space-y-3 text-sm">
                  <div>
                    <dt className="font-medium text-ink">Sent to your provider</dt>
                    <dd className="mt-0.5 text-body">Your question, table and column names, and the results of each calculation</dd>
                  </div>
                  <div>
                    <dt className="font-medium text-ink">Stays here</dt>
                    <dd className="mt-0.5 text-body">The imported copy of your data, and your keys, stored encrypted</dd>
                  </div>
                </dl>
              </TrustCard>
            </ul>
          </div>
        </section>

        <section id="connectors" tabIndex={-1} aria-labelledby="connectors-title" className={sectionCls}>
          <div className={cx(container, "grid gap-12 lg:grid-cols-[minmax(0,0.8fr)_minmax(0,1.2fr)] lg:gap-16")}>
            <div>
              <SectionHead
                id="connectors-title"
                kicker="Connectors"
                title="Bring the data you already have"
                lead="Files, databases, warehouses and business apps. Import one in a few steps, and import it again whenever its data changes."
              />
              <dl className="mt-10 grid max-w-[420px] grid-cols-2 gap-6 border-t border-border pt-6">
                {[
                  { value: CONNECTORS.length, label: "sources you can connect" },
                  { value: PROVIDERS.length, label: "AI providers to choose from" },
                ].map((fact) => (
                  <div key={fact.label} className="flex flex-col-reverse justify-end">
                    <dt className="mt-2 text-sm text-secondary">{fact.label}</dt>
                    <dd className="text-[44px] font-semibold leading-none tracking-[-0.04em] text-ink tabular-nums">{fact.value}</dd>
                  </div>
                ))}
              </dl>
              <Link href="/data" className={cx(btnLg.secondary, "mt-10")}>
                See all sources
                <Icon name="arrow-up" className="h-4 w-4 rotate-90" />
              </Link>
            </div>
            <div className="space-y-4">
              <ul className="grid grid-cols-2 gap-px overflow-hidden rounded-xl border border-border bg-border sm:grid-cols-3">
                {CONNECTOR_PICKS.map((c) => (
                  <li key={c.id} className="flex items-center gap-3 bg-surface px-4 py-4 text-base text-ink">
                    <ConnectorLogo id={c.id} size="md" />
                    <span className="min-w-0">{c.label}</span>
                  </li>
                ))}
              </ul>
              <div className={cx(cardCls, "p-5")}>
                <p className="text-sm text-secondary">Answers are written by the provider you choose, with your own key</p>
                <ul className="mt-4 flex flex-wrap gap-x-6 gap-y-3">
                  {PROVIDERS.map((id) => (
                    <li key={id} className="flex items-center gap-2 text-base text-ink">
                      <ProviderLogo providerId={id} />
                      {providerLabel(id)}
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          </div>
        </section>

        <section id="start" tabIndex={-1} aria-labelledby="start-title" className={cx(sectionCls, "border-y border-border bg-sidebar")}>
          <div className={container}>
            <SectionHead
              id="start-title"
              kicker="Get started"
              title="Your first answer in three steps"
              lead="Each step ticks itself off as you finish it, so you always know what's left."
            />
            <GetStarted />
          </div>
        </section>

        <section id="faq" tabIndex={-1} aria-labelledby="faq-title" className={sectionCls}>
          <div className={cx(container, "grid gap-10 lg:grid-cols-[minmax(0,0.8fr)_minmax(0,1.2fr)] lg:gap-16")}>
            <div>
              <SectionHead id="faq-title" kicker="FAQ" title="Asked before the first question" />
              <p className="mt-4 text-base leading-relaxed text-body">
                Something else?{" "}
                <a href={REPO_URL} className="font-medium text-ink underline decoration-ink/30 underline-offset-4 hover:decoration-ink">
                  The code, docs and open issues are on GitHub.
                </a>
              </p>
            </div>
            <div className={cx(cardCls, "divide-y divide-border px-6")}>
              {QUESTIONS.map((item) => (
                <details key={item.q} className="group">
                  <summary className="flex cursor-pointer list-none items-center justify-between gap-4 py-5 text-lg font-semibold leading-snug text-ink [&::-webkit-details-marker]:hidden">
                    {item.q}
                    <Icon name="plus" className="h-4 w-4 shrink-0 text-secondary transition-transform duration-200 ease-out group-open:rotate-45" />
                  </summary>
                  <p className="max-w-[62ch] animate-fade-in pb-6 pr-8 text-md leading-relaxed text-body">{item.a}</p>
                </details>
              ))}
            </div>
          </div>
        </section>

        <section aria-labelledby="cta-title" className="pb-20 sm:pb-28">
          <div className={container}>
            <div className="relative isolate overflow-hidden rounded-xl bg-ink px-6 py-14 text-canvas sm:px-14 sm:py-20 dark:bg-popover dark:text-ink dark:ring-1 dark:ring-inset dark:ring-ink/15">
              <div aria-hidden="true" className="absolute inset-0 -z-10 bg-[radial-gradient(rgb(var(--canvas)/0.14)_1px,transparent_1px)] [background-size:22px_22px] [mask-image:radial-gradient(ellipse_60%_80%_at_100%_50%,black,transparent)] dark:bg-[radial-gradient(rgb(var(--ink)/0.12)_1px,transparent_1px)]" />
              <h2 id="cta-title" className="max-w-[16ch] text-[32px] font-[650] leading-[1.05] tracking-[-0.035em] sm:text-[48px]">
                See the rows behind every number.
              </h2>
              <p className="mt-4 max-w-[480px] text-md leading-relaxed text-canvas/75 dark:text-body">
                Add a key, load the sample data, and ask your first question in a couple of minutes.
              </p>
              <div className="mt-8 flex flex-wrap gap-3">
                <a href="#start" className={btnLg.onInk}>
                  Get started
                  <Icon name="arrow-up" className="h-4 w-4 rotate-90" />
                </a>
                <Link href="/ask" className={btnLg.onInkSecondary}>
                  Open the app
                </Link>
              </div>
            </div>
          </div>
        </section>
      </main>

      <footer className="border-t border-border">
        <div className={cx(container, "grid gap-x-8 gap-y-10 py-14 sm:grid-cols-2 lg:grid-cols-[1.4fr_1fr_1fr_1fr]")}>
          <div>
            <span className="flex items-center gap-2">
              <LogoMark className="h-6 w-6" />
              <Wordmark />
            </span>
            <p className="mt-3 max-w-[320px] text-sm leading-relaxed text-secondary">Ask in plain language, and see where each number comes from.</p>
            <p className="mt-4 text-xs text-secondary">Version {pkg.version} · early release</p>
          </div>
          <nav aria-label="Product">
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
          <nav aria-label="On this page">
            <p className={eyebrow}>On this page</p>
            <ul className={footListCls}>
              {SECTIONS.map((s) => (
                <li key={s.id}>
                  <a href={`#${s.id}`} className={footLinkCls}>
                    {s.label}
                  </a>
                </li>
              ))}
              <li>
                <a href="#start" className={footLinkCls}>
                  Get started
                </a>
              </li>
            </ul>
          </nav>
          <nav aria-label="Project">
            <p className={eyebrow}>Project</p>
            <ul className={footListCls}>
              <li>
                <a href={REPO_URL} className={footLinkCls}>
                  GitHub
                </a>
              </li>
              <li>
                <a href={`${REPO_URL}/tree/main/docs`} className={footLinkCls}>
                  Docs
                </a>
              </li>
              <li>
                <a href={`${REPO_URL}/issues`} className={footLinkCls}>
                  Known issues
                </a>
              </li>
            </ul>
          </nav>
        </div>
      </footer>
    </div>
  );
}
