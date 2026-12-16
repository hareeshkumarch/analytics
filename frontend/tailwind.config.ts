import type { Config } from "tailwindcss";

const token = (name: string) => `rgb(var(--${name}) / <alpha-value>)`;

const config: Config = {
  content: ["./src/**/*.{ts,tsx}"],
  darkMode: ["class", '[data-theme="dark"]'],
  theme: {
    // Sharp corners: 2px on the options inside a control's track and on tags, 3px on buttons, fields and chips, 4px on
    // cards, menus and dialogs. `full` is only for status dots, the spinner and radio marks.
    borderRadius: {
      none: "0px",
      sm: "2px",
      md: "3px",
      lg: "4px",
      full: "9999px",
    },
    extend: {
      colors: {
        canvas: token("canvas"),
        panel: token("panel"),
        surface: token("surface"),
        ink: token("ink"),
        body: token("body"),
        secondary: token("muted"),
        border: token("border"),
        "border-strong": token("border-strong"),
        placeholder: token("placeholder"),
        bubble: token("bubble"),
        accent: {
          DEFAULT: token("accent"),
          hover: token("accent-hover"),
          soft: token("accent-soft"),
        },
        "on-accent": token("on-accent"),
        popover: token("popover"),
        brand: token("brand"),
        focus: token("focus"),
        ok: { DEFAULT: token("ok"), soft: token("ok-soft"), dot: token("ok-dot") },
        warn: { DEFAULT: token("warn"), soft: token("warn-soft"), dot: token("warn-dot") },
        err: { DEFAULT: token("err"), soft: token("err-soft"), dot: token("err-dot") },
        "data-1": token("data-1"),
      },
      // Controls, tables and metadata at 12-14px; running copy at 15px; headings at 17, 19 and 22px; the large
      // figure on Dashboard and Usage at 26px; page titles at 24px (28px from `sm`). Titles and headings carry a
      // tight line height of their own. Text fields use 16px on phones so iOS doesn't zoom in on focus.
      fontSize: {
        "2xs": "11px",
        xs: "12px",
        sm: "13px",
        base: "14px",
        md: "15px",
        lg: ["17px", { lineHeight: "1.4" }],
        xl: ["19px", { lineHeight: "1.3" }],
        "2xl": ["22px", { lineHeight: "1.2" }],
        figure: ["26px", { lineHeight: "1.1" }],
        title: ["24px", { lineHeight: "1.1" }],
        "title-lg": ["28px", { lineHeight: "1.1" }],
      },
      fontWeight: {
        medium: "450",
        semibold: "560",
      },
      fontFamily: {
        sans: ["var(--font-inter)", "Inter", "ui-sans-serif", "system-ui", "-apple-system", '"Segoe UI"', "sans-serif"],
        mono: ["var(--font-mono)", '"JetBrains Mono"', "ui-monospace", "SFMono-Regular", "Menlo", "Consolas", "monospace"],
      },
      letterSpacing: {
        heading: "-0.025em",
        label: "0.06em",
      },
    },
  },
  plugins: [],
};

export default config;
