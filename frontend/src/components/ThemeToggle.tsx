"use client";

import React from "react";
import { Icon, type IconName } from "@/components/Icon";
import { Segmented, cx, iconBtnLgCls } from "@/components/ui";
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

const NEXT: Record<ThemePreference, ThemePreference> = { system: "light", light: "dark", dark: "system" };

export function ThemeToggle({ compact = false, tip }: { compact?: boolean; tip?: (label: string) => React.ReactNode }) {
  const { preference, choose } = useTheme();

  if (compact) {
    const current = OPTIONS.find((o) => o.value === preference)?.label ?? "System";
    return (
      <button
        type="button"
        onClick={() => choose(NEXT[preference])}
        aria-label={`Theme: ${current}. Switch to ${NEXT[preference]}`}
        title={tip ? undefined : `Theme: ${current}`}
        className={cx(iconBtnLgCls, tip && "group relative")}
      >
        <ThemeIcon name={preference} />
        {tip?.(`Theme: ${current}`)}
      </button>
    );
  }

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
