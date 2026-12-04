/** @type {import('tailwindcss').Config} */

// ClaimWard theme.
//
// Every colour here resolves to a CSS custom property declared in
// src/app/globals.css, so there is exactly one place a value is written down
// and Tailwind never becomes a second source of truth.
//
// Two groups:
//
//   The semantic names (paper, forest, ink, decision) are what new work uses.
//
//   The legacy names (olive, cream, text, feedback) are what the four portals
//   and the shared components already use. They are kept so those screens keep
//   working, and each one is retired as its screen is redesigned. They point at
//   the same tokens, so the palette shift reaches them without a rewrite.

module.exports = {
  content: [
    "./src/pages/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/components/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/app/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      colors: {
        paper: {
          DEFAULT: "var(--paper)",
          raised: "var(--paper-raised)",
          sunken: "var(--paper-sunken)",
        },
        forest: {
          DEFAULT: "var(--forest)",
          deep: "var(--forest-deep)",
          soft: "var(--forest-soft)",
        },
        ink: {
          DEFAULT: "var(--ink)",
          muted: "var(--ink-muted)",
          faint: "var(--ink-faint)",
        },
        rule: {
          DEFAULT: "var(--rule)",
          strong: "var(--rule-strong)",
        },
        // The one accent. It means "the system has decided", and nothing else.
        decision: {
          DEFAULT: "var(--decision)",
          ink: "var(--decision-ink)",
          soft: "var(--decision-soft)",
        },
        outcome: {
          ok: "var(--ok)",
          warn: "var(--warn)",
          danger: "var(--danger)",
        },

        // Legacy. Retired screen by screen.
        olive: {
          light: "#A3B18A",
          dark: "var(--forest)",
          sage: "#DADFCB",
        },
        cream: {
          white: "var(--paper-raised)",
          ivory: "var(--paper)",
        },
        text: {
          primary: "var(--ink)",
          muted: "var(--ink-muted)",
        },
        feedback: {
          error: "var(--danger)",
          success: "var(--ok)",
        },
      },
      fontFamily: {
        display: "var(--font-display)",
        body: "var(--font-body)",
        mono: "var(--font-mono)",
      },
      spacing: {
        "3xs": "var(--space-3xs)",
        "2xs": "var(--space-2xs)",
        xs: "var(--space-xs)",
        s: "var(--space-s)",
        m: "var(--space-m)",
        l: "var(--space-l)",
        xl: "var(--space-xl)",
        "2xl": "var(--space-2xl)",
        "3xl": "var(--space-3xl)",
      },
      borderRadius: {
        s: "var(--radius-s)",
        m: "var(--radius-m)",
        l: "var(--radius-l)",
      },
      transitionTimingFunction: {
        out: "var(--ease-out)",
      },
      maxWidth: {
        prose: "65ch",
        shell: "1440px",
      },
    },
  },
  plugins: [],
};
