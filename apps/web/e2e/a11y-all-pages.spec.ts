import { expect, test } from "@playwright/test";
import { expectAccessible, pageAs } from "./helpers";

/**
 * Every page, as a user allowed to see it, passes axe (WCAG 2.1 A/AA: no serious or critical
 * violations) once its data has loaded. Journeys cover the interactive states (wizards, dialogs).
 */
const PAGES: { user: string; path: string; heading: RegExp }[] = [
  { user: "arjun.rao", path: "/app", heading: /^Hello, / },
  { user: "arjun.rao", path: "/app/transactions", heading: /Transactions/ },
  { user: "arjun.rao", path: "/app/payees", heading: /Payees/ },
  { user: "arjun.rao", path: "/app/transfer", heading: /Transfer money/ },
  { user: "arjun.rao", path: "/app/security", heading: /Security/ },
  { user: "arjun.rao", path: "/app/products", heading: /Products|For you/ },
  { user: "arjun.rao", path: "/app/products/loans", heading: /Products/ },
  { user: "arjun.rao", path: "/app/assistant", heading: /Aurora assistant/ },
  { user: "arjun.rao", path: "/app/privacy", heading: /Privacy/ },
  { user: "sam.supervisor", path: "/ops", heading: /Fraud monitoring/ },
  { user: "sam.supervisor", path: "/ops/fraud", heading: /Fraud monitoring/ },
  { user: "sam.supervisor", path: "/ops/alerts", heading: /Alerts/ },
  { user: "sam.supervisor", path: "/ops/rules", heading: /Rules/ },
  { user: "sam.supervisor", path: "/ops/audit", heading: /Audit/ },
  { user: "dev.data", path: "/ops/analytics", heading: /Behaviour analytics/ },
  { user: "dev.data", path: "/ops/recommendations", heading: /Recommendation/ },
  { user: "dev.data", path: "/ops/assistant", heading: /Assistant analytics/ },
];

for (const { user, path, heading } of PAGES) {
  test(`[A11Y] ${path} as ${user} has no serious or critical axe violations`, async ({ browser }) => {
    const page = await pageAs(browser, user);
    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1, name: heading })).toBeVisible({ timeout: 20_000 });
    // Wait for data-driven content (skeletons are aria-busy) before scanning.
    await expect(page.locator("[aria-busy='true']")).toHaveCount(0, { timeout: 20_000 });
    await expectAccessible(page, path);
    await page.close();
  });
}
