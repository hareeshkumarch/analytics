"use client";

import React, { useCallback, useState } from "react";
import { useRouter } from "next/navigation";
import { Icon } from "@/components/Icon";
import { btnLg, chipBtnCls, chipBtnOnCls, coarseTallCls, cx } from "@/components/ui";
import { FIGURES, type FigureId } from "@/features/landing/figures";
import { LandingCloud } from "@/features/landing/LandingCloud";

/**
 * The hero's working part: the app's own question box, the example questions, and the dot cloud they drive.
 *
 * You start by typing, as you would in the app. Enter (or the button) opens Ask with the question filled in, never
 * sent on its own (`/ask?q=…`). While you type the cloud stirs, and a question of your own scatters the example's
 * answer back into rows, since the page can't answer it; an example question fills the box and gathers its answer. The placeholder stays the same: a rotating example would often name a different question from
 * the figure the dots are showing. The box looks like the app's composer, so the page and the product match.
 */
export function LandingAsk() {
  const router = useRouter();
  const [question, setQuestion] = useState("");
  const [figureId, setFigureId] = useState<FigureId>(FIGURES[0].id);
  const [gathered, setGathered] = useState(false);
  const [stir, setStir] = useState(0);
  // Said to screen readers only after something the reader did, never for the cloud gathering by itself.
  const [said, setSaid] = useState("");
  const figure = FIGURES.find((f) => f.id === figureId) ?? FIGURES[0];
  const ownQuestion = question.trim() !== "" && !FIGURES.some((f) => f.question === question);

  const onFirstSeen = useCallback(() => setGathered(true), []);

  const submit = (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const asked = question.trim();
    router.push(asked ? `/ask?q=${encodeURIComponent(asked)}` : "/ask");
  };

  const pick = (id: FigureId) => {
    const next = FIGURES.find((f) => f.id === id) ?? FIGURES[0];
    setQuestion(next.question);
    setFigureId(next.id);
    setGathered(true);
    setSaid(`${next.caption}: ${next.text}.`);
  };

  const toggle = () => {
    const next = !gathered;
    setGathered(next);
    setSaid(next ? `${figure.caption}: ${figure.text}.` : "The answer is scattered back into rows.");
  };

  return (
    <>
      <form onSubmit={submit} className="mx-auto mt-8 w-full max-w-[680px]">
        <label htmlFor="landing-question" className="sr-only">
          Ask a question about your data
        </label>
        <div className="flex items-center gap-2 rounded-xl bg-popover p-2 pl-5 shadow-composer transition-shadow focus-within:shadow-[0_4px_20px_rgb(0_0_0/0.075),inset_0_0_0_2px_rgb(var(--focus))]">
          <input
            id="landing-question"
            type="text"
            value={question}
            onChange={(e) => {
              setQuestion(e.target.value);
              setStir((n) => n + 1);
              if (gathered && e.target.value !== figure.question) setGathered(false);
            }}
            placeholder="Ask about your data"
            autoComplete="off"
            enterKeyHint="go"
            maxLength={1000}
            // 16px from phones up so iOS doesn't zoom into the field on focus.
            className={cx("min-w-0 flex-1 bg-transparent py-2 text-[16px] text-ink placeholder:text-placeholder focus:outline-none", coarseTallCls)}
          />
          <button type="submit" className={cx(btnLg.primary, "shrink-0")}>
            Ask
            <Icon name="arrow-up" className="h-4 w-4 rotate-90" />
          </button>
        </div>
      </form>

      {/* Short labels keep the row inside the box's width; each puts its full question in the box. */}
      <div role="group" aria-label="Example questions" className="mx-auto mt-3 flex max-w-[680px] flex-wrap items-center justify-center gap-2">
        <span aria-hidden="true" className="text-xs text-secondary">
          Try
        </span>
        {FIGURES.map((f) => (
          <button
            key={f.id}
            type="button"
            aria-pressed={f.id === figure.id && question === f.question}
            onClick={() => pick(f.id)}
            className={cx(chipBtnCls, f.id === figure.id && question === f.question && chipBtnOnCls)}
          >
            <span className="sm:hidden">{f.short}</span>
            <span className="max-sm:hidden">{f.label}</span>
          </button>
        ))}
      </div>

      <div className="mt-8">
        <LandingCloud figure={figure} gathered={gathered} ownQuestion={ownQuestion} stir={stir} onToggle={toggle} onFirstSeen={onFirstSeen} />
      </div>
      <p role="status" className="sr-only">
        {said}
      </p>
    </>
  );
}
