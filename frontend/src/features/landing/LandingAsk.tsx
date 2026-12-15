"use client";

import React, { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Icon } from "@/components/Icon";
import { btnLg, coarseTallCls, cx } from "@/components/ui";
import { Handles } from "@/features/landing/Frame";
import { useProviders } from "@/lib/workspace";

/**
 * The hero's question box: the app's own composer. Enter (or the button) opens Ask with the question filled in, never
 * sent on its own (`/ask?q=…`). Under it, what a first answer needs, so a question never meets a missing key unwarned.
 */
export function LandingAsk() {
  const router = useRouter();
  const [question, setQuestion] = useState("");
  const providers = useProviders();
  const hasKey = providers.data?.providers.some((p) => p.configured) ?? false;

  const submit = (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const asked = question.trim();
    router.push(asked ? `/ask?q=${encodeURIComponent(asked)}` : "/ask");
  };

  return (
    <div className="w-full max-w-[560px]">
      <form onSubmit={submit}>
        <label htmlFor="landing-question" className="sr-only">
          Ask a question about your data
        </label>
        <div className="relative flex items-center gap-2 rounded-md bg-popover p-2 pl-4 shadow-composer transition-shadow focus-within:shadow-composer-focus">
            <Handles />
          <Icon name="search" className="h-4 w-4 shrink-0 text-secondary" />
          <input
            id="landing-question"
            type="text"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="Which customers refunded the most?"
            autoComplete="off"
            enterKeyHint="go"
            maxLength={1000}
            className={cx("min-w-0 flex-1 bg-transparent py-2 text-[16px] text-ink placeholder:text-placeholder focus:outline-none", coarseTallCls)}
          />
          <button type="submit" className={cx(btnLg.primary, "shrink-0")}>
            Ask
            <Icon name="arrow-up" className="h-4 w-4 rotate-90" />
          </button>
        </div>
      </form>
      <p className="mt-3 flex items-start gap-2 text-sm leading-relaxed text-secondary">
        {hasKey ? (
          <>
            <Icon name="check" className="mt-0.5 h-4 w-4 shrink-0 text-ok" />
            <span>Your AI key is set. Ask about any dataset you have approved.</span>
          </>
        ) : (
          <>
            <Icon name="sliders" className="mt-0.5 h-4 w-4 shrink-0" />
            <span>
              Answers need a key from OpenAI, Anthropic, Gemini or another provider.{" "}
              <Link href="/settings#providers" className="font-medium text-ink underline decoration-ink/30 underline-offset-4 hover:decoration-ink">
                Add your key
              </Link>
            </span>
          </>
        )}
      </p>
    </div>
  );
}
