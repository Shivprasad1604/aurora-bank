# ADR 0011 — Web UI: design tokens and native accessible components instead of Tailwind and Radix

- **Status:** Superseded in part by [ADR 0023](0023-aurora-visual-theme.md): the owner accepted tokens and native components (no Tailwind or Radix) and asked for a more polished look.
- **Date:** 2026-11-07

## Context

SPEC 8 lists Tailwind CSS and Radix UI for the front end. SPEC 4 and 16.1 also require a token-based design system (teal `#0F5C63`, amber `#F2A541`, slate and status colours), WCAG 2.2 AA, Lighthouse performance ≥ 85 and accessibility ≥ 95, and a shared component library in `packages/ui`.

## Decision

`packages/ui` implements the design system with:

- **CSS custom properties** (`tokens.css`) for colours, spacing, radius, shadow and focus ring, plus a small set of layout and component classes.
- **Native semantics** for the interactive parts: `<dialog>` for ConfirmDialog and Drawer (focus trapping and Esc come with the browser), `role="tablist"` with arrow-key handling for Tabs, `<fieldset>`/`<legend>` for OTP entry and grouped questions, `<table>` with `aria-sort` for DataTable, and `aria-live` regions for async status and toasts.
- **ECharts through `echarts/core`**, loading only the bar and line charts, lazily. This halves the chart bundle (1,054 KB → 540 KB, of which 181 KB is the gzipped download).

## Rationale

- The component set is small, around 25 components. Native elements already provide the behaviour Radix would add for these cases (modal focus, Esc, tab semantics) with no runtime cost.
- One token file serves both the customer and staff areas. There is no Tailwind build step, and no utility-class churn in TSX.
- Accessibility is verified rather than assumed: Testing Library tests for keyboard behaviour, and axe scans in every Playwright journey (0 serious or critical violations so far).

## Consequences

- If the human prefers the spec's stack, the switch is contained: components keep their props and markup contracts, so moving to Tailwind classes or Radix primitives only changes `packages/ui`, not the pages.
- Theming, such as a dark mode, is done by redefining the CSS variables.
