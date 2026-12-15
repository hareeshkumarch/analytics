"use client";

import React, { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { Icon } from "@/components/Icon";
import { LogoMark, Wordmark } from "@/components/Logo";
import { ThemeToggle } from "@/components/ThemeToggle";
import { btn, coarseTallCls, cx, navActiveCls } from "@/components/ui";
import { APP_LINKS, SECTIONS, container, type SectionId } from "@/features/landing/content";
import { scrollBehavior } from "@/lib/motion";

/** Scrolls to a section of this page (smoothly unless reduced motion is on) and moves focus there. */
function jumpTo(event: React.MouseEvent<HTMLAnchorElement>, id: string) {
  const target = document.getElementById(id);
  if (!target) return;
  event.preventDefault();
  target.scrollIntoView({ behavior: scrollBehavior(), block: "start" });
  target.focus({ preventScroll: true });
  window.history.replaceState(null, "", `#${id}`);
}

/** The section crossing the middle of the window, so the bar can mark where the reader is. */
function useCurrentSection(): SectionId | null {
  const [current, setCurrent] = useState<SectionId | null>(null);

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

/** Closes the menu on Escape (returning focus to its button), on a press outside the bar, or when focus leaves it. */
function useDismiss(open: boolean, close: () => void, root: React.RefObject<HTMLElement | null>, button: React.RefObject<HTMLElement | null>) {
  useEffect(() => {
    if (!open) return;
    const outside = (target: EventTarget | null) => !root.current?.contains(target as Node | null);
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      close();
      button.current?.focus();
    };
    const onPointer = (e: PointerEvent) => outside(e.target) && close();
    const onFocus = (e: FocusEvent) => outside(e.target) && close();
    document.addEventListener("keydown", onKey);
    document.addEventListener("pointerdown", onPointer);
    document.addEventListener("focusin", onFocus);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("pointerdown", onPointer);
      document.removeEventListener("focusin", onFocus);
    };
  }, [open, close, root, button]);
}

const linkCls = "inline-flex min-h-[32px] items-center rounded-md px-3 text-base font-medium transition-colors duration-100";
const idleCls = "text-body hover:bg-ink/[0.06] hover:text-ink dark:hover:bg-ink/[0.1]";
const menuRowCls = "flex min-h-[44px] items-center gap-3 rounded-md px-3 text-md text-ink transition-colors hover:bg-ink/[0.06] dark:hover:bg-ink/[0.1]";

/**
 * A flush bar: the logo, this page's sections, and the ways into the app. It gains a hairline and a backing once the
 * page moves under it. Below 1024px the links fold into a menu that opens under the bar.
 */
export function LandingNav() {
  const current = useCurrentSection();
  const [scrolled, setScrolled] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const barRef = useRef<HTMLDivElement>(null);
  const menuButtonRef = useRef<HTMLButtonElement>(null);
  const closeMenu = React.useCallback(() => setMenuOpen(false), []);
  useDismiss(menuOpen, closeMenu, barRef, menuButtonRef);

  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 8);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  return (
    <>
      {menuOpen && <div aria-hidden="true" className="fixed inset-0 z-30 animate-fade-in bg-black/30 lg:hidden" />}
      <header
        className={cx(
          "sticky top-0 z-40 border-b transition-[background-color,border-color] duration-200",
          scrolled || menuOpen ? "border-border bg-canvas/90 backdrop-blur-md" : "border-transparent bg-canvas",
        )}
      >
        <div ref={barRef} className={container}>
          <div className="flex h-16 items-center gap-6">
            <Link
              href="/"
              aria-label="Stitch home"
              onClick={(e) => {
                e.preventDefault();
                window.scrollTo({ top: 0, behavior: scrollBehavior() });
                window.history.replaceState(null, "", window.location.pathname);
              }}
              className={cx("flex items-center gap-2 rounded-md", coarseTallCls)}
            >
              <LogoMark className="h-7 w-7" />
              <Wordmark className="text-2xl max-[359px]:hidden" />
            </Link>
            <nav aria-label="On this page" className="hidden items-center gap-0.5 lg:flex">
              {SECTIONS.map((s) => (
                <a
                  key={s.id}
                  href={`#${s.id}`}
                  onClick={(e) => jumpTo(e, s.id)}
                  aria-current={current === s.id ? "location" : undefined}
                  className={cx(linkCls, current === s.id ? navActiveCls : idleCls)}
                >
                  {s.label}
                </a>
              ))}
            </nav>
            <div className="ml-auto flex items-center gap-1.5 [@media(pointer:coarse)]:gap-3">
              <ThemeToggle compact />
              <Link href="/ask" className={cx(btn.ghost, "max-sm:hidden")}>
                Open app
              </Link>
              <a href="#start" onClick={(e) => jumpTo(e, "start")} className={btn.primary}>
                Get started
              </a>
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

          {menuOpen && (
            <nav
              id="landing-menu"
              aria-label="Menu"
              className="grid max-h-[calc(100dvh-4.5rem)] animate-fade-in gap-x-6 gap-y-5 overflow-y-auto border-t border-border py-4 sm:grid-cols-2 lg:hidden"
            >
              <div>
                <p className="px-3 text-xs font-medium uppercase tracking-[0.12em] text-secondary">On this page</p>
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
                <p className="px-3 text-xs font-medium uppercase tracking-[0.12em] text-secondary">Product</p>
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
