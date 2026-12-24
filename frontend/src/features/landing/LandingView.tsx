import React from "react";
import localFont from "next/font/local";
import Link from "next/link";
import { OutcomeBadge } from "@/components/AnswerVerification";
import { ConnectorLogo, ProviderLogo } from "@/components/ConnectorLogo";
import { Icon, type IconName } from "@/components/Icon";
import { LogoMark, Wordmark } from "@/components/Logo";
import { btnLg, coarseTallCls, cx } from "@/components/styles";
import { AnswerPreview } from "@/features/landing/AnswerPreview";
import { APP_LINKS, CONNECTOR_PICKS, PROVIDERS, QUESTIONS, REPO_URL, SECTIONS, container } from "@/features/landing/content";
import { EXAMPLES } from "@/features/landing/figures";
import { frame, Handles, Rule } from "@/features/landing/Frame";
import { GetStarted } from "@/features/landing/GetStarted";
import { LandingAsk } from "@/features/landing/LandingAsk";
import { LandingNav } from "@/features/landing/LandingNav";
import { CONNECTORS, type ConnectorId } from "@/lib/connectors";
import { providerLabel } from "@/lib/names";
import pkg from "../../../package.json";

const displayItalic = localFont({
  src: "../../../node_modules/@fontsource-variable/newsreader/files/newsreader-latin-wght-italic.woff2",
  weight: "200 800",
  style: "italic",
  display: "swap",
});

const eyebrow = "text-sm font-medium text-secondary";
const h2Cls = "text-[32px] font-[650] leading-[1.04] tracking-[-0.035em] text-ink [text-wrap:balance] sm:text-[48px]";
const leadCls = "mt-5 max-w-[600px] text-md leading-relaxed text-body sm:text-lg";
const sectionCls = "scroll-mt-16 focus:outline-none";
const headPad = "py-16 sm:py-20";
const visualCls = "rounded-lg border border-border bg-canvas p-4 dark:bg-sidebar";
const panelCls = "rounded-md border border-ink/15 bg-surface shadow-[0_32px_64px_-36px_rgb(0_0_0/0.4)] dark:shadow-[0_32px_64px_-36px_rgb(0_0_0/0.9)]";
const dotGrid = "bg-[radial-gradient(rgb(var(--pattern-dot))_1px,transparent_1px)] [background-size:18px_18px]";
const gridPaper =
  "bg-[linear-gradient(to_right,rgb(var(--border))_1px,transparent_1px),linear-gradient(to_bottom,rgb(var(--border))_1px,transparent_1px)] [background-size:56px_56px]";
const footLinkCls = `rounded-sm text-body underline-offset-4 transition-colors hover:text-ink hover:underline [@media(pointer:coarse)]:inline-flex [@media(pointer:coarse)]:items-center ${coarseTallCls}`;
const footListCls = "mt-3 space-y-2 text-sm [@media(pointer:coarse)]:mt-1 [@media(pointer:coarse)]:space-y-0";

function SectionHead({ id, title, lead, center }: { id: string; title: string; lead?: string; center?: boolean }) {
  return (
    <div className={cx("max-w-[760px]", center && "mx-auto text-center")}>
      <h2 id={id} className={h2Cls}>
        {title}
      </h2>
      {lead && <p className={cx(leadCls, center && "mx-auto")}>{lead}</p>}
    </div>
  );
}

function SourceChip({ id, children }: { id: ConnectorId; children: React.ReactNode }) {
  return (
    <span className="mx-0.5 inline-flex items-center gap-1.5 whitespace-nowrap rounded-md border border-border bg-surface py-0.5 pl-1 pr-2.5 align-middle text-md font-medium leading-normal text-ink">
      <ConnectorLogo id={id} />
      {children}
    </span>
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

const STEPS: { tag: string; title: string; body: string; visual: React.ReactNode; wide?: boolean }[] = [
  {
    tag: "Connect",
    title: "Connect your data",
    body: "Upload a file or connect a database, warehouse or app. Stitch imports a read-only copy and answers from it.",
    visual: (
      <ul className={cx(panelCls, "grid grid-cols-3 gap-px overflow-hidden bg-border")} aria-hidden="true">
        {CONNECTOR_PICKS.slice(0, 6).map((c) => (
          <li key={c.id} className="flex flex-col items-center gap-2 bg-surface px-2 py-5 text-center text-xs text-body">
            <ConnectorLogo id={c.id} size="md" />
            <span className="w-full truncate">{c.label.split(",")[0]}</span>
          </li>
        ))}
      </ul>
    ),
  },
  {
    tag: "Approve",
    title: "Approve what the numbers mean",
    body: "Check how revenue, orders and refunds are counted, once. Every answer after that counts them the same way.",
    visual: (
      <div aria-hidden="true" className={cx(panelCls, "p-5")}>
        <div className="flex items-center justify-between gap-2">
          <p className="text-lg font-semibold text-ink">Net sales</p>
          <span className="inline-flex min-h-[22px] items-center gap-1.5 rounded-full bg-ok-soft px-2 text-2xs font-medium text-ok">
            <span className="h-1.5 w-1.5 rounded-full bg-ok-dot" />
            Approved
          </span>
        </div>
        <p className="mt-1 text-sm text-secondary">Paid orders minus refunds</p>
        <ul className="mt-4 space-y-2 border-t border-border pt-4">
          <Check>Each order counted once</Check>
          <Check>Cancelled orders left out</Check>
          <Check>Amounts in INR</Check>
        </ul>
      </div>
    ),
  },
  {
    tag: "Ask",
    title: "Ask, and check the answer",
    body: "Ask in plain words. Each figure in the answer opens to the rows it came from. Try it here: press a line of the working to light up the rows it adds up.",
    visual: <AnswerPreview />,
    wide: true,
  },
];

const OUTCOME_NOTES: { outcome: string; note: string }[] = [
  { outcome: "success", note: "Every number and statement matches the results" },
  { outcome: "partial_success", note: "Something is missing or unsettled, and it says what" },
  { outcome: "needs_review", note: "Something didn't match, so look before you use it" },
];

function TrustCard({ icon, title, body, className, children }: { icon: IconName; title: string; body: string; className?: string; children: React.ReactNode }) {
  return (
    <li className={cx("flex flex-col bg-canvas p-6 sm:p-8", className)}>
      <span className="grid h-9 w-9 place-items-center rounded-md bg-ink/[0.05] text-ink dark:bg-ink/[0.1]">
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

export function LandingView() {
  return (
    <div className="relative min-h-screen overflow-x-clip bg-canvas text-ink">
      <div aria-hidden="true" className={cx(frame, "pointer-events-none !absolute inset-y-0 left-1/2 -translate-x-1/2 border-x border-border max-sm:hidden")} />
      <LandingNav />

      <main id="main" tabIndex={-1} className="focus:outline-none">
        <section className="relative isolate overflow-hidden">
          <div aria-hidden="true" className={cx("absolute inset-0 -z-10 [mask-image:radial-gradient(ellipse_70%_65%_at_50%_35%,black,transparent)]", gridPaper)} />
          <div className={cx(container, "flex flex-col items-center pb-20 pt-14 text-center sm:pb-24 sm:pt-20 lg:pb-28")}>
            <div className="flex w-full animate-rise flex-col items-center [animation-duration:600ms]">
              <p className="inline-flex items-center gap-2 border border-border bg-surface px-3 py-1 font-mono text-2xs uppercase tracking-[0.06em] text-body sm:tracking-[0.14em]">
                <span aria-hidden="true" className="h-1.5 w-1.5 rounded-full bg-ok-dot" />
                Early release · runs on your own machine
              </p>
              <h1 className="mt-8 text-[clamp(2.75rem,8.6vw,6.75rem)] leading-[0.95] text-ink sm:mt-10">
                <span className="block font-[700] tracking-[-0.055em]">Ask your data.</span>
                <span className={cx(displayItalic.className, "block font-[380] tracking-[-0.035em]")}>Check every number.</span>
              </h1>
            </div>
            <div className="flex w-full animate-rise flex-col items-center [animation-delay:150ms] [animation-duration:600ms]">
              <p className="mt-8 max-w-[720px] text-lg leading-[2] text-body [text-wrap:pretty] sm:mt-10 sm:text-xl">
                Stitch answers questions about your{" "}
                <span className="whitespace-nowrap">
                  <SourceChip id="file">files</SourceChip>,
                </span>{" "}
                <SourceChip id="postgresql">databases</SourceChip> and <SourceChip id="stripe">business apps</SourceChip> in plain language, and links every figure to
                the rows it came from.
              </p>
              <div className="mt-10 flex w-full justify-center text-left">
                <LandingAsk />
              </div>
              <ul className="mt-7 flex flex-wrap justify-center gap-x-5 gap-y-2">
                <Check tone="muted">No account to create</Check>
                <Check tone="muted">Your data stays local</Check>
                <Check tone="muted">Bring your own AI key</Check>
              </ul>
            </div>
          </div>
        </section>

        <section aria-label="Works with">
          <Rule label="Works with" />
          <ul className={cx(frame, "grid grid-cols-2 gap-px border-b border-border bg-border sm:grid-cols-4")}>
            {CONNECTOR_PICKS.slice(0, 8).map((c) => (
              <li key={c.id} className="flex items-center justify-center gap-2.5 bg-canvas px-3 py-7 text-sm font-medium text-body sm:text-base">
                <ConnectorLogo id={c.id} />
                {c.label}
              </li>
            ))}
          </ul>
        </section>

        <section id="how" tabIndex={-1} aria-labelledby="how-title" className={cx(sectionCls, "mt-12 sm:mt-16")}>
          <Rule label="How it works" />
          <div className={cx(container, headPad)}>
            <SectionHead
              center
              id="how-title"
              title="From raw tables to an answer you can check"
              lead="Three steps, and the second one happens once. After that, every question is counted the same way."
            />
          </div>
          <ol className={cx(frame, "border-t border-border")}>
            {STEPS.map((step, i) => (
              <li key={step.title} className={cx("grid border-b border-border", !step.wide && "lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]")}>
                <div className={cx("px-5 py-10 sm:px-8 lg:py-14", !step.wide && "lg:pr-12")}>
                  <p className="font-mono text-2xs uppercase tracking-[0.16em] text-secondary">
                    0{i + 1} · {step.tag}
                  </p>
                  <h3 className="mt-4 text-[26px] font-[620] leading-[1.15] tracking-[-0.025em] text-ink sm:text-[32px]">{step.title}</h3>
                  <p className="mt-3 max-w-[52ch] text-md leading-relaxed text-body">{step.body}</p>
                </div>
                <div className={cx("flex items-center justify-center border-t border-border px-5 py-10 sm:px-10 sm:py-14", dotGrid, !step.wide && "lg:border-l lg:border-t-0")}>
                  <div className={cx("w-full", step.wide ? "max-w-[1000px]" : "max-w-[420px]")}>{step.visual}</div>
                </div>
              </li>
            ))}
          </ol>
        </section>

        <section id="trust" tabIndex={-1} aria-labelledby="trust-title" className={cx(sectionCls, "mt-12 sm:mt-16")}>
          <Rule label="Why trust it" />
          <div className={cx(container, headPad)}>
            <SectionHead id="trust-title" title="Built so you never take a number on faith" />
          </div>
          <ul className={cx(frame, "grid gap-px border-y border-border bg-border lg:grid-cols-3")}>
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
                    <dd className="mt-0.5 text-body">Any imported copy of your data, and your keys and saved logins, stored encrypted</dd>
                  </div>
                </dl>
              </TrustCard>
            </ul>
        </section>

        <section id="connectors" tabIndex={-1} aria-labelledby="connectors-title" className={cx(sectionCls, "mt-12 sm:mt-16")}>
          <Rule label="Connectors" />
          <div className={cx(container, headPad, "grid gap-12 lg:grid-cols-[minmax(0,0.8fr)_minmax(0,1.2fr)] lg:gap-16")}>
            <div>
              <SectionHead
                id="connectors-title"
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
                    <dd className={cx(displayItalic.className, "text-[56px] font-[400] leading-none tracking-[-0.03em] text-ink tabular-nums")}>{fact.value}</dd>
                  </div>
                ))}
              </dl>
              <Link href="/data" className={cx(btnLg.secondary, "mt-10")}>
                See all sources
                <Icon name="arrow-up" className="h-4 w-4 rotate-90" />
              </Link>
            </div>
            <div>
              <ul className="grid grid-cols-2 gap-px border border-border bg-border sm:grid-cols-3">
                {CONNECTOR_PICKS.map((c) => (
                  <li key={c.id} className="flex items-center gap-3 bg-canvas px-4 py-4 text-base text-ink">
                    <ConnectorLogo id={c.id} size="md" />
                    <span className="min-w-0">{c.label}</span>
                  </li>
                ))}
              </ul>
              <div className="border-x border-b border-border p-5">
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

        <section id="start" tabIndex={-1} aria-labelledby="start-title" className={cx(sectionCls, "mt-12 sm:mt-16")}>
          <Rule label="Get started" />
          <div className={cx(container, headPad)}>
            <SectionHead id="start-title" title="Your first answer in three steps" lead="Each step ticks itself off as you finish it, so you always know what's left." />
            <GetStarted />
          </div>
        </section>

        <section id="faq" tabIndex={-1} aria-labelledby="faq-title" className={cx(sectionCls, "mt-8 sm:mt-12")}>
          <Rule label="FAQ" />
          <div className={cx(container, headPad, "grid gap-10 lg:grid-cols-[minmax(0,0.8fr)_minmax(0,1.2fr)] lg:gap-16")}>
            <div>
              <SectionHead id="faq-title" title="Asked before the first question" />
              <p className="mt-5 text-base leading-relaxed text-body">
                Something else?{" "}
                <a href={REPO_URL} className="font-medium text-ink underline decoration-ink/30 underline-offset-4 hover:decoration-ink">
                  The code, docs and open issues are on GitHub.
                </a>
              </p>
            </div>
            <div className="divide-y divide-border border-y border-border">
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

        <section aria-labelledby="cta-title" className="pb-20 pt-4 sm:pb-28">
          <div className={container}>
            <div className="relative isolate overflow-hidden bg-ink px-6 py-16 text-center text-canvas sm:px-14 sm:py-24 dark:bg-popover dark:text-ink dark:ring-1 dark:ring-inset dark:ring-ink/15">
              <div
                aria-hidden="true"
                className="absolute inset-0 -z-10 bg-[linear-gradient(to_right,rgb(var(--canvas)/0.09)_1px,transparent_1px),linear-gradient(to_bottom,rgb(var(--canvas)/0.09)_1px,transparent_1px)] [background-size:56px_56px] [mask-image:radial-gradient(ellipse_70%_90%_at_50%_50%,black,transparent)] dark:bg-[linear-gradient(to_right,rgb(var(--ink)/0.07)_1px,transparent_1px),linear-gradient(to_bottom,rgb(var(--ink)/0.07)_1px,transparent_1px)]"
              />
              <h2 id="cta-title" className="mx-auto max-w-[18ch] text-[34px] leading-[1.02] tracking-[-0.04em] sm:text-[56px]">
                <span className="block font-[680]">See the rows</span>
                <span className={cx(displayItalic.className, "block font-[380] tracking-[-0.025em]")}>behind every number.</span>
              </h2>
              <p className="mx-auto mt-5 max-w-[480px] text-md leading-relaxed text-canvas/75 dark:text-body">
                Add a key, load the sample data, and ask your first question in a couple of minutes.
              </p>
              <div className="mt-10 flex flex-wrap justify-center gap-4">
                <a href="#start" className={cx(btnLg.onInk, "relative !rounded-none")}>
                  <Handles />
                  Get started
                  <Icon name="arrow-up" className="h-4 w-4 rotate-90" />
                </a>
                <Link href="/ask" className={cx(btnLg.onInkSecondary, "!rounded-none")}>
                  Open the app
                </Link>
              </div>
            </div>
          </div>
        </section>
      </main>

      <footer>
        <Rule />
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
