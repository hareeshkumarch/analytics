"use client";

import React, { useEffect, useRef, useState } from "react";
import { Icon, IconName } from "@/components/Icon";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { QueryClient, QueryClientProvider, useQueryClient } from "@tanstack/react-query";
import { shouldRetry } from "@/lib/api/client";
import { useUiStore } from "@/lib/store";
import { HScroll } from "@/components/HScroll";
import { LogoMark, Wordmark } from "@/components/Logo";
import { ThemeToggle } from "@/components/ThemeToggle";
import { Toaster } from "@/components/Toaster";
import { Notice, Spinner, btn, coarseTallCls, cx, monoLabelCls, navActiveCls, navIdleCls, pageWidthCls, shellPadCls } from "@/components/ui";
import { useUnsavedDraftWarning } from "@/features/dashboard/draft";
import { dashboardHref, useDashboards } from "@/lib/api/dashboards";
import { useHealth, useReady, useServerDown } from "@/lib/workspace";

const APPLE_DEVICES = ["mac", "iphone", "ipad"];

// Order follows the user journey: ask, bring in data, keep answers, watch spend, configure.
const NAV = [
  { href: "/ask", label: "Ask", icon: "chat" },
  { href: "/data", label: "Data", icon: "db" },
  { href: "/dashboard", label: "Dashboard", icon: "grid" },
  { href: "/usage", label: "Usage", icon: "gauge" },
  { href: "/settings", label: "Settings", icon: "sliders" },
] as const;

const COLLAPSE_KEY = "stitch.sidebarCollapsed";

const NAV_ICONS: Record<string, IconName> = { chat: "chat", db: "database", grid: "grid", gauge: "gauge", sliders: "sliders" };

function NavIcon({ name, className = "h-4 w-4" }: { name: string; className?: string }) {
  return <Icon name={NAV_ICONS[name] ?? "sliders"} className={className} />;
}

function RailTip({ show, children }: { show: boolean; children: React.ReactNode }) {
  if (!show) return null;
  return (
    <span
      role="tooltip"
      className="pointer-events-none absolute left-full top-1/2 z-50 ml-3 -translate-y-1/2 whitespace-nowrap rounded-md bg-ink px-2.5 py-1.5 text-xs font-medium text-canvas opacity-0 shadow-pop transition-opacity duration-150 group-hover:opacity-100 group-focus-visible:opacity-100"
    >
      {children}
    </span>
  );
}

/**
 * After moving to another page, put focus on that page's heading (or <main>) so keyboard and screen-reader users
 * start at the new content instead of on the sidebar link they used. Skipped on first load, for query-string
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

function DashboardLinks({ pathname, className }: { pathname: string | null; className: string }) {
  const dashboards = useDashboards();
  if (dashboards.length < 2) return null;
  return (
    <ul aria-label="Dashboards" className={cx("mb-1 flex max-h-[38vh] flex-col gap-0.5 overflow-y-auto", className)}>
      {dashboards.map((dashboard) => {
        const href = dashboardHref(dashboard);
        const active = pathname === href;
        return (
          <li key={dashboard.dashboard_id}>
            <Link
              href={href}
              title={dashboard.name}
              aria-current={active ? "page" : undefined}
              className={cx(
                "flex h-7 items-center rounded-md pl-[34px] pr-2 text-sm transition-colors [@media(pointer:coarse)]:h-11",
                active ? `${navActiveCls} font-medium` : `text-secondary hover:text-ink ${navIdleCls}`,
              )}
            >
              <span className="truncate">{dashboard.name}</span>
            </Link>
          </li>
        );
      })}
    </ul>
  );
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
  const collapsed = useUiStore((s) => s.sidebarCollapsed);
  const setSidebarCollapsed = useUiStore((s) => s.setSidebarCollapsed);
  const [animate, setAnimate] = useState(false);
  const [isMac, setIsMac] = useState(false);
  const isActive = (href: string) => pathname === href || Boolean(pathname?.startsWith(`${href}/`));
  // When the user expands the sidebar, its labels fade in a beat behind the width so they don't pop in clipped.
  // Only after a toggle: on a page load the labels are simply there.
  const [fadeLabels, setFadeLabels] = useState(false);
  useFocusPageOnNavigate(pathname);
  useUnsavedDraftWarning();
  const labelFade = fadeLabels ? "animate-fade-in [animation-delay:80ms]" : "";

  useEffect(() => {
    setIsMac(APPLE_DEVICES.some((device) => (navigator.platform || navigator.userAgent).toLowerCase().includes(device)));
    let saved: string | null = null;
    try {
      saved = window.localStorage.getItem(COLLAPSE_KEY);
    } catch {}
    setSidebarCollapsed(saved === null ? window.innerWidth < 900 : saved === "1");
    const id = window.requestAnimationFrame(() => setAnimate(true));
    return () => window.cancelAnimationFrame(id);
  }, [setSidebarCollapsed]);

  const toggle = () => {
    const next = !useUiStore.getState().sidebarCollapsed;
    if (!next) setFadeLabels(true);
    setSidebarCollapsed(next);
    try {
      window.localStorage.setItem(COLLAPSE_KEY, next ? "1" : "0");
    } catch {}
  };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.key.toLowerCase() !== "b" || e.shiftKey || e.altKey) return;
      const el = e.target as HTMLElement | null;
      if (el && (el.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName))) return;
      e.preventDefault();
      toggle();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const skipLink = (
    <a
      href="#main"
      className="sr-only z-[60] rounded-md bg-ink px-4 py-2 text-sm font-medium text-canvas focus:not-sr-only focus:fixed focus:left-3 focus:top-3"
    >
      Skip to content
    </a>
  );

  // The landing page is the product's front door: it brings its own header and footer, and needs no sidebar or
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
      <div className="flex min-h-screen flex-col overflow-x-clip bg-canvas text-ink md:flex-row">
        <header className="sticky top-0 z-30 border-b border-border bg-canvas/95 px-4 pb-2.5 pt-3 backdrop-blur-md md:hidden">
          <div className="flex items-center gap-2">
            <Link href="/ask" aria-label="Stitch home" className="-my-2 flex min-h-11 min-w-0 items-center gap-2 rounded-md">
              <LogoMark className="h-7 w-7 shrink-0" />
              <Wordmark className="min-w-0 truncate text-2xl" />
            </Link>
            <div className="ml-auto flex items-center gap-2">
              <ThemeToggle compact />
            </div>
          </div>
          <HScroll className="-mx-1 mt-2.5 hidden sm:block" fadeFrom="from-canvas" label="Primary navigation">
          <nav aria-label="Primary Navigation" className="flex w-max gap-1 px-1 pb-0.5">
            {NAV.map((item) => {
              const active = isActive(item.href);
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  aria-current={active ? "page" : undefined}
                  className={`inline-flex min-h-[32px] ${coarseTallCls} shrink-0 items-center rounded-md px-3 text-base transition-colors ${
                    active ? `${navActiveCls} font-medium` : `text-ink ${navIdleCls}`
                  }`}
                >
                  {item.label}
                </Link>
              );
            })}
          </nav>
          </HScroll>
        </header>

        <aside
          aria-label="Sidebar"
          className={`${
            // On touch screens the collapsed rail is a little wider, so each icon row is 44 by 44.
            collapsed ? "md:w-[52px] md:[@media(pointer:coarse)]:w-[62px]" : "md:w-[216px]"
          } sticky top-0 z-20 hidden h-screen shrink-0 flex-col border-r border-border bg-sidebar py-4 md:flex ${
            animate ? "transition-[width] duration-200 ease-out" : ""
          } ${
            "px-2"
          }`}
        >
          <Link
            href="/ask"
            aria-label="Stitch home"
            className={`group relative flex h-10 items-center gap-2 ${collapsed ? "justify-center" : "px-2"}`}
          >
            <LogoMark className="h-6 w-6" />
            {!collapsed && (
              <span className={cx("min-w-0", labelFade)}>
                <Wordmark className="block text-xl" />
              </span>
            )}
          </Link>

          {!collapsed && (
            <p aria-hidden="true" className={cx(monoLabelCls, "mb-2 mt-3 px-2", labelFade)}>
              Workspace
            </p>
          )}
          <nav aria-label="Primary Navigation" className={cx("flex flex-col gap-0.5", collapsed && "mt-3")}>
            {NAV.map((item) => {
              const active = isActive(item.href);
              return (
                <React.Fragment key={item.href}>
                  <Link
                    href={item.href}
                    aria-label={collapsed ? item.label : undefined}
                    aria-current={active ? "page" : undefined}
                    className={`group relative flex h-8 items-center gap-2.5 rounded-md text-base transition-colors [@media(pointer:coarse)]:h-11 ${
                      collapsed ? "justify-center" : "px-2"
                    } ${
                      // The current page: a stronger tint and a heavier label. No accent bar.
                      active ? `${navActiveCls} font-semibold` : `font-medium text-ink ${navIdleCls}`
                    }`}
                  >
                    <span className="text-ink">
                      <NavIcon name={item.icon} />
                    </span>
                    {!collapsed && <span className={cx("truncate", labelFade)}>{item.label}</span>}
                    <RailTip show={collapsed}>{item.label}</RailTip>
                  </Link>
                  {item.href === "/dashboard" && !collapsed && <DashboardLinks pathname={pathname} className={labelFade} />}
                </React.Fragment>
              );
            })}
          </nav>

          <div className="mt-auto space-y-2">
            {collapsed ? (
              <div className="flex justify-center">
                <ThemeToggle compact side="right" tip={(label) => <RailTip show>{label}</RailTip>} />
              </div>
            ) : (
              <ThemeToggle />
            )}

            <button
              type="button"
              onClick={toggle}
              aria-expanded={!collapsed}
              aria-label={collapsed ? `Expand sidebar (${isMac ? "⌘ B" : "Ctrl B"})` : `Collapse sidebar (${isMac ? "⌘ B" : "Ctrl B"})`}
              className={`group relative flex h-8 w-full items-center gap-2.5 rounded-md text-base text-secondary transition-colors hover:text-ink [@media(pointer:coarse)]:h-11 ${navIdleCls} ${
                collapsed ? "justify-center" : "px-2"
              }`}
            >
              <Icon name="panel-left" className={`h-4 w-4 shrink-0 transition-transform duration-200 ${collapsed ? "rotate-180" : ""}`} />
              {!collapsed && (
                <>
                  <span className={cx("flex-1 text-left", labelFade)}>Collapse</span>
                  <span className="opacity-0 transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100 [@media(pointer:coarse)]:hidden">
                    <kbd className="rounded-sm border border-border bg-canvas px-1.5 py-0.5 font-sans text-2xs text-secondary">{isMac ? "⌘ B" : "Ctrl B"}</kbd>
                  </span>
                </>
              )}
              <RailTip show={collapsed}>Expand · {isMac ? "⌘ B" : "Ctrl B"}</RailTip>
            </button>
          </div>
        </aside>

        <main
          id="main"
          tabIndex={-1}
          className={cx("min-w-0 flex-1 focus:outline-none", shellPadCls)}
        >
          {/* Ask spans the full width so its history rail stays flush with the sidebar; other pages keep a readable cap,
              anchored to the same left edge, so the page title doesn't move between pages on a wide screen. */}
          <div className={cx("w-full", pathname !== "/ask" && pageWidthCls)}>
            <ServerDownNotice />
            {/* Keyed by route so each page fades in on arrival; query-string changes within a page don't replay it. */}
            <div key={pathname} className="animate-fade-in">
              {children}
            </div>
          </div>
        </main>

        <nav
          aria-label="Primary Navigation"
          className="fixed inset-x-0 bottom-0 z-30 grid grid-cols-5 border-t border-border bg-canvas/95 pb-[env(safe-area-inset-bottom)] backdrop-blur-md sm:hidden"
        >
          {NAV.map((item) => {
            const active = isActive(item.href);
            return (
              <Link
                key={item.href}
                href={item.href}
                aria-current={active ? "page" : undefined}
                className={`flex min-h-[56px] flex-col items-center justify-center gap-1 text-xs transition-colors ${
                  active ? "font-semibold text-ink" : "text-secondary hover:text-ink"
                }`}
              >
                <span className={`flex h-6 w-10 items-center justify-center rounded-md ${active ? "bg-ink/[0.1] text-ink" : ""}`}>
                  <NavIcon name={item.icon} className="h-5 w-5" />
                </span>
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
