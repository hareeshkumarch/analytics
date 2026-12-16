import React from "react";
import Link from "next/link";
import { OutcomeBadge } from "@/components/AnswerVerification";
import { ConnectorLogo, ProviderLogo } from "@/components/ConnectorLogo";
import { Icon } from "@/components/Icon";
import { LogoMark, Wordmark } from "@/components/Logo";
import { btnLg, coarseTallCls, cx, eyebrowCls, leadCls } from "@/components/styles";
import { Badge } from "@/components/ui";
import { AnswerPreview } from "@/features/landing/AnswerPreview";
import { APP_LINKS, CONNECTOR_PICKS, PROVIDERS, QUESTIONS, REPO_URL, SECTIONS, container } from "@/features/landing/content";
import { EXAMPLES } from "@/features/landing/figures";
import { frame, Rule } from "@/features/landing/Frame";
import { GetStarted } from "@/features/landing/GetStarted";
import { LandingAsk } from "@/features/landing/LandingAsk";
import { LandingNav } from "@/features/landing/LandingNav";
import { CONNECTORS, CATEGORY_LABELS } from "@/lib/connectors";
import { providerLabel } from "@/lib/names";
import pkg from "../../../package.json";

const h2Cls = "text-[30px] font-semibold leading-[1.1] tracking-heading text-ink [text-wrap:balance] sm:text-[40px]";
const sectionCls = "scroll-mt-[var(--bar-h)] focus:outline-none";
const bodyPad = "pb-14 pt-8 sm:pb-20 sm:pt-10";
const visualCls = "rounded-lg border border-border bg-surface";
const footLinkCls = `rounded-sm text-body underline-offset-4 transition-colors duration-150 hover:text-ink hover:underline [@media(pointer:coarse)]:inline-flex [@media(pointer:coarse)]:items-center ${coarseTallCls}`;
const footListCls = "mt-3 space-y-2 text-sm [@media(pointer:coarse)]:mt-1 [@media(pointer:coarse)]:space-y-0";

function SectionHead({ id, title, lead, className }: { id: string; title: string; lead?: string; className?: string }) {
  return (
    <div className={className}>
      <h2 id={id} className={h2Cls}>
        {title}
      </h2>
      {lead && <p className={cx(leadCls, "mt-4")}>{lead}</p>}
    </div>
  );
}

function Check({ children }: { children: React.ReactNode }) {
  return (
    <li className="flex items-start gap-2 text-sm leading-snug text-body">
      <Icon name="check" className="mt-0.5 h-4 w-4 shrink-0 text-ok" />
      {children}
    </li>
  );
}

const HERO_FACTS: { term: string; detail: string }[] = [
  { term: "Runs on", detail: "Your own machine, listening on localhost only" },
  { term: "Your data", detail: "Imported as a read-only copy that stays local" },
  { term: "Every figure", detail: "Linked to the rows it was counted from" },
  { term: "Cost", detail: "Paid to your AI provider at their prices, capped per day" },
  { term: "Account", detail: "None to create" },
];

const STEPS: { tag: string; title: string; body: string; visual: React.ReactNode }[] = [
  {
    tag: "Connect",
    title: "Connect your data",
    body: "Upload a file or connect a database, warehouse or app. Stitch imports a read-only copy and answers from it.",
    visual: (
      <ul className={cx(visualCls, "divide-y divide-border")} aria-hidden="true">
        {CONNECTOR_PICKS.slice(0, 5).map((c) => {
          const connector = CONNECTORS.find((k) => k.id === c.id);
          return (
            <li key={c.id} className="flex items-center gap-3 px-4 py-2.5 text-sm text-ink">
              <ConnectorLogo id={c.id} />
              <span className="min-w-0 flex-1 truncate">{c.label}</span>
              {connector && <span className="font-mono text-2xs uppercase tracking-label text-secondary">{CATEGORY_LABELS[connector.category]}</span>}
            </li>
          );
        })}
      </ul>
    ),
  },
  {
    tag: "Approve",
    title: "Approve what the numbers mean",
    body: "Check how revenue, orders and refunds are counted, once. Every answer after that counts them the same way.",
    visual: (
      <div aria-hidden="true" className={cx(visualCls, "p-5")}>
        <div className="flex items-center justify-between gap-2">
          <p className="text-lg font-semibold text-ink">Net sales</p>
          <Badge tone="ok" dot>
            Approved
          </Badge>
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
  },
];

const OUTCOME_NOTES: { outcome: string; note: string }[] = [
  { outcome: "success", note: "Every figure matches its rows" },
  { outcome: "partial_success", note: "Some checks couldn't run, and it says which" },
  { outcome: "needs_review", note: "Something didn't match, so look before you use it" },
];

function TrustCell({ title, body, className, children }: { title: string; body: string; className?: string; children: React.ReactNode }) {
  return (
    <li className={cx("flex flex-col bg-canvas p-5 sm:p-7", className)}>
      <h3 className="text-lg font-semibold tracking-[-0.01em] text-ink">{title}</h3>
      <p className="mt-1.5 max-w-prose text-base leading-[1.6] text-body">{body}</p>
      <div className="mt-5 flex-1">{children}</div>
    </li>
  );
}

function SourceTrace() {
  const example = EXAMPLES[0];
  const rows = example.tables.flatMap((t) => t.rows.map((r) => ({ ...r, table: t.name }))).filter((r) => r.line);
  return (
    <div aria-hidden="true" className="grid gap-4 sm:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)] sm:items-start">
      <p className="text-md leading-[1.6] text-body">
        Net sales in October were{" "}
        <span className="bg-accent-soft px-1 font-mono font-medium text-ink underline decoration-accent decoration-2 underline-offset-4">{example.figure}</span>{" "}
        after ₹3,500 of refunds. A repeated order row was counted once, and one cancelled order was left out.
      </p>
      <div className={visualCls}>
        <p className="flex items-center justify-between border-b border-border bg-panel px-3 py-2 text-xs">
          <span className="font-medium text-ink">{example.figure} comes from</span>
          <span className="font-mono text-secondary">{rows.length} rows</span>
        </p>
        <ul className="py-1">
          {rows.map((r, i) => (
            <li key={`${r.id}-${i}`} className="grid grid-cols-[4.5rem_minmax(0,1fr)_auto] gap-2 px-3 py-1 font-mono text-xs text-body">
              <span className="text-secondary">{r.table}</span>
              <span className="text-ink">{r.id}</span>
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
        <section className={cx(container, "grid gap-10 py-12 sm:py-16 lg:grid-cols-12 lg:gap-8 lg:py-20")}>
          <div className="lg:col-span-7">
            <p className={cx(eyebrowCls, "flex items-center gap-2")}>
              <span aria-hidden="true" className="h-1.5 w-1.5 rounded-full bg-ok-dot" />
              Early release · Runs on your own machine
            </p>
            <h1 className="mt-5 text-[40px] font-semibold leading-[1.1] tracking-heading text-ink sm:text-[56px] lg:text-[60px]">
              <span className="block">Ask your data.</span>
              <span className="block text-secondary">Check every number.</span>
            </h1>
            <p className={cx(leadCls, "mt-6 sm:text-[16px]")}>
              Stitch answers questions about your files, databases and business apps in plain language, and links every figure to the rows it
              came from.
            </p>
            <div className="mt-8">
              <LandingAsk />
            </div>
          </div>
          <dl className="self-end border-t border-border lg:col-span-5 lg:col-start-8">
            {HERO_FACTS.map((fact) => (
              <div key={fact.term} className="grid grid-cols-[7rem_minmax(0,1fr)] gap-4 border-b border-border py-3">
                <dt className={cx(eyebrowCls, "pt-0.5")}>{fact.term}</dt>
                <dd className="text-sm leading-snug text-body">{fact.detail}</dd>
              </div>
            ))}
          </dl>
        </section>

        <section id="how" tabIndex={-1} aria-labelledby="how-title" className={sectionCls}>
          <Rule index="01" label="How it works" />
          <div className={cx(container, bodyPad)}>
            <SectionHead
              id="how-title"
              title="From raw tables to an answer you can check"
              lead="Three steps, and the second one happens once. After that, every question is counted the same way."
            />
            <ol className="mt-10 border-b border-border">
              {STEPS.map((step, i) => (
                <li key={step.title} className="grid gap-6 border-t border-border py-8 lg:grid-cols-12 lg:gap-8">
                  <div className="lg:col-span-4">
                    <p className={eyebrowCls}>
                      <span className="text-ink">0{i + 1}</span> · {step.tag}
                    </p>
                    <h3 className="mt-3 text-2xl font-semibold tracking-heading text-ink">{step.title}</h3>
                    <p className="mt-2 max-w-prose text-md leading-[1.6] text-body">{step.body}</p>
                  </div>
                  <div className={cx("lg:col-span-8", i < 2 && "max-w-[480px]")}>{step.visual}</div>
                </li>
              ))}
            </ol>
          </div>
        </section>

        <section id="trust" tabIndex={-1} aria-labelledby="trust-title" className={sectionCls}>
          <Rule index="02" label="Why trust it" />
          <div className={cx(container, bodyPad)}>
            <SectionHead
              id="trust-title"
              title="Built so you never take a number on faith"
              lead="Answers are checked against your data before you read them, and the AI never runs a query of its own."
            />
            <ul className="mt-10 grid gap-px border border-border bg-border lg:grid-cols-3">
              <TrustCell
                className="lg:col-span-2"
                title="Every figure has a source"
                body="Click a number in an answer to see the rows it came from and how they add up, including the rows that were left out and why."
              >
                <SourceTrace />
              </TrustCell>
              <TrustCell title="Checked before you read it" body="Figures are matched against the rows they cite before the answer is shown.">
                <ul className="space-y-3">
                  {OUTCOME_NOTES.map((o) => (
                    <li key={o.outcome} className="flex flex-col items-start gap-1.5">
                      <OutcomeBadge outcome={o.outcome} />
                      <span className="text-sm text-body">{o.note}</span>
                    </li>
                  ))}
                </ul>
              </TrustCell>
              <TrustCell title="The AI can't invent a calculation" body="It proposes a plan, and Stitch checks it against your data before anything runs.">
                <ul className="space-y-2">
                  <Check>Only your approved definitions</Check>
                  <Check>Every column checked against your data</Check>
                  <Check>Read-only, so nothing is changed</Check>
                </ul>
              </TrustCell>
              <TrustCell title="Questions stay within a budget" body="A question stops at a limit on model calls and time, and at a cost cap if you set one.">
                <ul className="space-y-2">
                  <Check>Cost of every question on the Usage page</Check>
                  <Check>200 questions and $25 a day by default</Check>
                  <Check>Another model takes over if one fails</Check>
                </ul>
              </TrustCell>
              <TrustCell title="What leaves your machine" body="Answers are written by the AI provider you choose. Here is what it sees.">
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
              </TrustCell>
            </ul>
          </div>
        </section>

        <section id="connectors" tabIndex={-1} aria-labelledby="connectors-title" className={sectionCls}>
          <Rule index="03" label="Connectors" />
          <div className={cx(container, bodyPad, "grid gap-10 lg:grid-cols-12 lg:gap-8")}>
            <div className="lg:col-span-4">
              <SectionHead
                id="connectors-title"
                title="Bring the data you already have"
                lead="Files, databases, warehouses and business apps. Import one in a few steps, and import it again whenever its data changes."
              />
              <dl className="mt-8 grid grid-cols-2 border-y border-border">
                {[
                  { value: CONNECTORS.length, label: "Sources you can connect" },
                  { value: PROVIDERS.length, label: "AI providers to choose from" },
                ].map((fact, i) => (
                  <div key={fact.label} className={cx("flex flex-col-reverse justify-end py-4", i === 1 && "border-l border-border pl-4")}>
                    <dt className="mt-2 text-sm text-secondary">{fact.label}</dt>
                    <dd className="font-mono text-[40px] font-medium leading-none tracking-[-0.04em] text-ink tabular-nums">{fact.value}</dd>
                  </div>
                ))}
              </dl>
              <Link href="/data" className={cx(btnLg.secondary, "mt-8")}>
                See all sources
                <Icon name="arrow-up" className="h-4 w-4 rotate-90" />
              </Link>
            </div>
            <div className="lg:col-span-8">
              <ul className="grid grid-cols-2 gap-px border border-border bg-border sm:grid-cols-3">
                {CONNECTOR_PICKS.map((c) => (
                  <li key={c.id} className="flex items-center gap-3 bg-canvas px-4 py-3.5 text-base text-ink">
                    <ConnectorLogo id={c.id} />
                    <span className="min-w-0">{c.label}</span>
                  </li>
                ))}
              </ul>
              <div className="border-x border-b border-border p-5">
                <p className={eyebrowCls}>Answers written by the provider you choose, with your own key</p>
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

        <section id="start" tabIndex={-1} aria-labelledby="start-title" className={sectionCls}>
          <Rule index="04" label="Get started" />
          <div className={cx(container, bodyPad)}>
            <SectionHead id="start-title" title="Your first answer in three steps" lead="Each step ticks itself off as you finish it, so you always know what's left." />
            <GetStarted />
          </div>
        </section>

        <section id="faq" tabIndex={-1} aria-labelledby="faq-title" className={sectionCls}>
          <Rule index="05" label="FAQ" />
          <div className={cx(container, bodyPad, "grid gap-10 lg:grid-cols-12 lg:gap-8")}>
            <div className="lg:col-span-4">
              <SectionHead id="faq-title" title="Asked before the first question" />
              <p className="mt-4 text-base leading-[1.6] text-body">
                Something else?{" "}
                <a href={REPO_URL} className="font-medium text-accent underline decoration-accent/40 underline-offset-4 hover:decoration-accent">
                  The code, docs and open issues are on GitHub.
                </a>
              </p>
            </div>
            <div className="divide-y divide-border border-y border-border lg:col-span-8">
              {QUESTIONS.map((item) => (
                <details key={item.q} className="group">
                  <summary className="flex cursor-pointer list-none items-center justify-between gap-4 py-4 text-md font-semibold leading-snug text-ink [&::-webkit-details-marker]:hidden">
                    {item.q}
                    <Icon name="plus" className="h-4 w-4 shrink-0 text-secondary group-open:rotate-45" />
                  </summary>
                  <p className="max-w-prose pb-5 pr-8 text-md leading-[1.6] text-body">{item.a}</p>
                </details>
              ))}
            </div>
          </div>
        </section>

        <section aria-labelledby="cta-title" className="border-t border-border bg-panel">
          <div className={cx(container, "grid gap-8 py-14 sm:py-16 lg:grid-cols-12 lg:items-end lg:gap-8")}>
            <div className="lg:col-span-8">
              <h2 id="cta-title" className={h2Cls}>
                See the rows behind every number.
              </h2>
              <p className={cx(leadCls, "mt-4")}>Add a key, load the sample data, and ask your first question in a couple of minutes.</p>
            </div>
            <div className="flex flex-wrap gap-3 lg:col-span-4 lg:justify-end">
              <a href="#start" className={btnLg.primary}>
                Get started
                <Icon name="arrow-up" className="h-4 w-4 rotate-90" />
              </a>
              <Link href="/ask" className={btnLg.secondary}>
                Open the app
              </Link>
            </div>
          </div>
        </section>
      </main>

      <footer className="border-t border-border">
        <div className={cx(container, "grid gap-x-8 gap-y-10 py-12 sm:grid-cols-2 lg:grid-cols-12")}>
          <div className="lg:col-span-6">
            <span className="flex items-center gap-2">
              <LogoMark className="h-6 w-6" />
              <Wordmark />
            </span>
            <p className="mt-3 max-w-[320px] text-sm leading-relaxed text-secondary">Ask in plain language, and see where each number comes from.</p>
            <p className="mt-4 font-mono text-2xs uppercase tracking-label text-secondary">Version {pkg.version} · early release</p>
          </div>
          <nav aria-label="Product" className="lg:col-span-2">
            <p className={eyebrowCls}>Product</p>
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
          <nav aria-label="On this page" className="lg:col-span-2">
            <p className={eyebrowCls}>On this page</p>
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
          <nav aria-label="Project" className="lg:col-span-2">
            <p className={eyebrowCls}>Project</p>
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
