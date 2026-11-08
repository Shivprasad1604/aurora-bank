# ADR 0023 — Aurora visual theme (customer and staff areas)

- **Status:** Accepted (owner asked for a UI that suits the application, 2026-11-08). Settles the open question in [ADR 0011](0011-web-ui-tokens-instead-of-tailwind.md): keep design tokens and native accessible components, no Tailwind or Radix.
- **Date:** 2026-11-08

## Context
The first UI was correct and accessible but generic: a flat teal bar, a text-only menu and identical tiles. A bank needs to look trustworthy and calm, and the staff area must never be mistaken for the customer area.

## Decision
- One theme layer at the end of `packages/ui/src/tokens.css`, so every page changes without touching page logic: rounder cards (16 px), softer shadows, a canvas background, a gradient primary button, uppercase table headers, small motion that respects `prefers-reduced-motion`.
- `AppShell` takes `variant: "customer" | "ops"`. Customers get a light, sticky bar and a white menu with icons. Staff get a dark navy bar and rail with a mint active marker.
- New `packages/ui/src/icons.tsx`: line icons, an Aurora brand mark (two arcs over a horizon) and an initials avatar. All decorative and `aria-hidden`, so link names and tests do not change.
- The home page's total balance is a gradient hero card; each account card has an accent bar.
- No new dependency, no web fonts (the CSP allows only `'self'`), no change to colours' meaning: status is still carried by text and icons as well as colour.

## Consequences
- Contrast was kept at AA by construction (white on teal/navy, slate-600 or darker on white); re-run the axe suite (`make e2e`) after any palette change.
- Screenshots in `docs/manual/img` show the old look until recaptured.

## Addendum: sign-in page and assistant (same day)
- Keycloak's sign-in pages use a custom login theme, `infra/keycloak/theme` (`parent=keycloak.v2`, only CSS added), mounted at `/opt/keycloak/themes/aurora` (and copied in `infra/docker/keycloak.Dockerfile`). The realm file sets `loginTheme: aurora`; an already-imported realm needs `kcadm.sh update realms/aurora -s loginTheme=aurora` and a Keycloak restart, because imports skip existing realms.
- Error boxes are left-aligned and compact, the assistant has a welcome state, and chat bubbles use the brand gradient.
