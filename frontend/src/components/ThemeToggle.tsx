"use client";

import React, { useEffect, useRef, useState } from "react";
import { Icon, type IconName } from "@/components/Icon";
import { Segmented, cx, iconBtnLgCls, menuItemCls, popoverCls } from "@/components/ui";
import { ThemePreference, useTheme } from "@/lib/theme";

const OPTIONS: { value: ThemePreference; label: string }[] = [
  { value: "system", label: "System" },
  { value: "light", label: "Light" },
  { value: "dark", label: "Dark" },
];

const ICONS: Record<ThemePreference, IconName> = { system: "monitor", light: "sun", dark: "moon" };

function ThemeIcon({ name }: { name: ThemePreference }) {
  return <Icon name={ICONS[name]} className="h-[16px] w-[16px]" />;
}

/**
 * The compact theme control: a button showing the theme in force (sun or moon) that opens the three choices as a
 * small menu, so it never cycles through states the reader can't see. It opens below the button, or to its right in
 * the collapsed sidebar.
 */
function ThemeMenu({ side, tip }: { side: "below" | "right"; tip?: (label: string) => React.ReactNode }) {
  const { preference, resolved, choose } = useTheme();
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const current = preference === "system" ? `System (${resolved})` : (OPTIONS.find((o) => o.value === preference)?.label ?? "System");

  useEffect(() => {
    if (!open) return;
    const onPointer = (e: PointerEvent) => {
      if (!rootRef.current?.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      setOpen(false);
      buttonRef.current?.focus();
    };
    document.addEventListener("pointerdown", onPointer);
    document.addEventListener("keydown", onKey);
    menuRef.current?.querySelector<HTMLButtonElement>('[aria-checked="true"]')?.focus();
    return () => {
      document.removeEventListener("pointerdown", onPointer);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  function onMenuKey(e: React.KeyboardEvent<HTMLDivElement>) {
    const items = Array.from(e.currentTarget.querySelectorAll<HTMLButtonElement>("[role=menuitemradio]"));
    const idx = items.indexOf(document.activeElement as HTMLButtonElement);
    const to = e.key === "ArrowDown" ? idx + 1 : e.key === "ArrowUp" ? idx - 1 : e.key === "Home" ? 0 : e.key === "End" ? items.length - 1 : null;
    if (to === null) return;
    e.preventDefault();
    items[(to + items.length) % items.length]?.focus();
  }

  return (
    <div
      ref={rootRef}
      className="relative"
      onBlur={(e) => {
        if (open && !rootRef.current?.contains(e.relatedTarget as Node | null)) setOpen(false);
      }}
    >
      <button
        ref={buttonRef}
        type="button"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={`Theme: ${current}`}
        title={tip ? undefined : `Theme: ${current}`}
        onClick={() => setOpen((o) => !o)}
        className={cx(iconBtnLgCls, tip && "group relative")}
      >
        <Icon name={resolved === "dark" ? "moon" : "sun"} className="h-[16px] w-[16px]" />
        {!open && tip?.(`Theme: ${current}`)}
      </button>
      {open && (
        <div
          ref={menuRef}
          role="menu"
          tabIndex={-1}
          aria-label="Theme"
          onKeyDown={onMenuKey}
          className={cx(
            "absolute z-50 min-w-[160px] animate-pop-in p-1",
            popoverCls,
            side === "right" ? "bottom-0 left-full ml-2 origin-bottom-left" : "right-0 top-full mt-2 origin-top-right",
          )}
        >
          {OPTIONS.map((o) => (
            <button
              key={o.value}
              type="button"
              role="menuitemradio"
              aria-checked={preference === o.value}
              onClick={() => {
                choose(o.value);
                setOpen(false);
                buttonRef.current?.focus();
              }}
              className={cx(menuItemCls, "gap-2.5")}
            >
              <ThemeIcon name={o.value} />
              <span className="flex-1">{o.label}</span>
              {preference === o.value && <Icon name="check" className="h-3.5 w-3.5" />}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

export function ThemeToggle({
  compact = false,
  side = "below",
  tip,
}: {
  compact?: boolean;
  side?: "below" | "right";
  tip?: (label: string) => React.ReactNode;
}) {
  const { preference, choose } = useTheme();

  if (compact) return <ThemeMenu side={side} tip={tip} />;

  return (
    // Icons only, with the word "Theme" beside them: three labelled buttons were squeezed into the sidebar's width.
    <div className="flex items-center justify-between gap-3 pl-2">
      <span className="text-sm text-secondary">Theme</span>
      <Segmented
        label="Theme"
        value={preference}
        onChange={choose}
        options={OPTIONS.map((o) => ({ ...o, icon: ICONS[o.value], title: `${o.label} theme` }))}
      />
    </div>
  );
}
