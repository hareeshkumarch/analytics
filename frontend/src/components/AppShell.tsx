"use client";

import React, { useEffect, useRef, useState } from "react";
import { Icon, IconName } from "@/components/Icon";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { QueryClient, QueryClientProvider, useQueryClient } from "@tanstack/react-query";
import { shouldRetry } from "@/lib/api/client";
import { LogoMark, Wordmark } from "@/components/Logo";
import { ThemeToggle } from "@/components/ThemeToggle";
import { Toaster } from "@/components/Toaster";
import { Notice, Spinner, btn, cx, pageWidthCls, shellPadCls, shellXCls } from "@/components/ui";
import { useHealth, useReady, useServerDown } from "@/lib/workspace";

// Order follows the user journey: ask, bring in data, keep answers, watch spend, configure.
const NAV = [
  { href: "/ask", label: "Ask", icon: "chat" },
  { href: "/data", label: "Data", icon: "database" },
  { href: "/dashboard", label: "Dashboard", icon: "grid" },
  { href: "/usage", label: "Usage", icon: "gauge" },
  { href: "/settings", label: "Settings", icon: "sliders" },
] as const satisfies readonly { href: string; label: string; icon: IconName }[];

/**
 * After moving to another page, put focus on that page's heading (or <main>) so keyboard and screen-reader users
 * start at the new content instead of on the navigation link they used. Skipped on first load, for query-string
 * changes, and when the page has already focused something inside <main> itself.
 */
function useFocusPageOnNavigate(pathname: string | null) {
  const previous = useRef(pathname);
  useEffect(() => {
    if (previous.current === pathname) return;
    previous.current = pathname;
    const id = window.requestAnimationFrame(() => {
      const main = document.getElementById("main");
      if (!main || main.contains(document.activeElement)) return;
      const heading = main.querySelector<HTMLElement>("h1");
      if (heading) {
        if (!heading.hasAttribute("tabindex")) heading.setAttribute("tabindex", "-1");
        heading.dataset.routeFocus = "";
      }
      (heading ?? main).focus({ preventScroll: true });
    });
    return () => window.cancelAnimationFrame(id);
  }, [pathname]);
}

/** One explanation for the whole app when the API is unreachable, instead of an error per request. */
function ServerDownNotice() {
  const health = useHealth();
  const ready = useReady();
  const qc = useQueryClient();
  const down = useServerDown();
  const wasDown = useRef(false);

  useEffect(() => {
    if (wasDown.current && !down) void qc.invalidateQueries();
    wasDown.current = down;
  }, [down, qc]);

  if (!down) return null;
  const checking = health.isFetching || ready.isFetching;
  return (
    <Notice
      tone="err"
      title="Can't reach the Stitch server"
      className="mb-6"
      action={
        <button type="button" className={btn.secondary} disabled={checking}
          onClick={() => {
            void health.refetch();
            void ready.refetch();
          }}
        >
          {checking && <Spinner />}
          Try again
        </button>
      }
    >
      Your data and answers will appear once the server is running again. This page checks every few seconds.
    </Notice>
  );
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          // Retry network and server errors only; a 404 or 409 won't change on retry.
          queries: { retry: shouldRetry, staleTime: 15_000 },
          mutations: { retry: false },
        },
      })
  );
  const isActive = (href: string) => pathname === href || Boolean(pathname?.startsWith(`${href}/`));
  useFocusPageOnNavigate(pathname);

  const skipLink = (
    <a
      href="#main"
      className="sr-only z-[60] rounded-md bg-ink px-4 py-2 text-sm font-medium text-canvas focus:not-sr-only focus:fixed focus:left-3 focus:top-3"
    >
      Skip to content
    </a>
  );

  // The landing page is the product's front door: it brings its own header and footer, and needs no app bar or
  // server check around it.
  if (pathname === "/") {
    return (
      <QueryClientProvider client={queryClient}>
        {skipLink}
        {children}
      </QueryClientProvider>
    );
  }

  return (
    <QueryClientProvider client={queryClient}>
      {skipLink}
      <div className={cx("flex min-h-screen flex-col overflow-x-clip bg-canvas text-ink", shellXCls)}>
        <header className="sticky top-0 z-30 h-[var(--bar-h)] border-b border-border bg-canvas">
          <div className="flex h-full items-stretch gap-6 px-[var(--shell-x)]">
            <Link href="/ask" aria-label="Stitch home" className="flex items-center gap-2 self-center rounded-md [@media(pointer:coarse)]:min-h-11">
              <LogoMark className="h-6 w-6" />
              <Wordmark className="text-md" />
            </Link>
            <nav aria-label="Primary Navigation" className="hidden items-stretch gap-1 sm:flex">
              {NAV.map((item) => {
                const active = isActive(item.href);
                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    aria-current={active ? "page" : undefined}
                    className={cx(
                      "-mb-px inline-flex items-center border-b-2 px-2.5 text-sm font-medium transition-colors duration-150 focus-visible:[outline-offset:-2px]",
                      active ? "border-accent text-ink" : "border-transparent text-secondary hover:text-ink"
                    )}
                  >
                    {item.label}
                  </Link>
                );
              })}
            </nav>
            <div className="ml-auto flex items-center">
              <ThemeToggle />
            </div>
          </div>
        </header>

        <main id="main" tabIndex={-1} className={cx("min-w-0 flex-1 focus:outline-none", shellPadCls)}>
          {/* Ask spans the full width so its history rail stays flush with the window's edge; other pages keep a
              readable cap, anchored to the same left edge as the bar's logo. */}
          <div className={cx("w-full", pathname !== "/ask" && pageWidthCls)}>
            <ServerDownNotice />
            {children}
          </div>
        </main>

        <nav
          aria-label="Primary Navigation"
          className="fixed inset-x-0 bottom-0 z-30 grid grid-cols-5 border-t border-border bg-canvas pb-[env(safe-area-inset-bottom)] sm:hidden"
        >
          {NAV.map((item) => {
            const active = isActive(item.href);
            return (
              <Link
                key={item.href}
                href={item.href}
                aria-current={active ? "page" : undefined}
                className={cx(
                  "-mt-px flex min-h-[56px] flex-col items-center justify-center gap-1 border-t-2 text-xs transition-colors duration-150 focus-visible:[outline-offset:-2px]",
                  active ? "border-accent font-medium text-accent" : "border-transparent text-secondary hover:text-ink"
                )}
              >
                <Icon name={item.icon} className="h-5 w-5" />
                {item.label}
              </Link>
            );
          })}
        </nav>
      </div>
      <Toaster />
    </QueryClientProvider>
  );
}
