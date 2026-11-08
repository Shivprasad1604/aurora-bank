import { expect, test, type Page } from "@playwright/test";
import { mkdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { apiAs, pageAs } from "../e2e/helpers";

const here = path.dirname(fileURLToPath(import.meta.url));
const OUT = path.resolve(here, "../../../docs/manual/img");
mkdirSync(OUT, { recursive: true });

async function shoot(page: Page, name: string, url: string, heading: RegExp) {
  await page.goto(url);
  await expect(page.getByRole("heading", { level: 1, name: heading })).toBeVisible({ timeout: 20_000 });
  await expect(page.locator("[aria-busy='true']")).toHaveCount(0, { timeout: 20_000 });
  await page.waitForLoadState("networkidle");
  await page.screenshot({ path: path.join(OUT, `${name}.png`) });
}

const CUSTOMER: [string, string, RegExp][] = [
  ["home", "/app", /^Hello, /],
  ["transactions", "/app/transactions", /Transactions/],
  ["payees", "/app/payees", /Payees/],
  ["transfer", "/app/transfer", /Transfer money/],
  ["security", "/app/security", /Security/],
  ["products", "/app/products", /Products/],
  ["assistant", "/app/assistant", /Aurora assistant/],
  ["privacy", "/app/privacy", /Privacy/],
];

test("customer screenshots", async ({ browser }) => {
  const page = await pageAs(browser, "asha.verma");
  for (const [name, url, heading] of CUSTOMER) await shoot(page, `customer-${name}`, url, heading);
});

test("staff screenshots", async ({ browser }) => {
  const ana = await pageAs(browser, "ana.analyst");
  await shoot(ana, "ops-fraud", "/ops/fraud", /Fraud monitoring/);
  await shoot(ana, "ops-alerts", "/ops/alerts", /Alerts/);
  const { request } = await apiAs(ana);
  const queue = (await (await request.get("/api/ops/alerts")).json()) as {
    items: { case_id: string; created_at: string }[];
  };
  expect(queue.items.length, "an open case (run `make demo-scam` first)").toBeGreaterThan(0);
  // A clean example: the case with the fewest alerts (a customer's alerts share one case, and
  // test runs make some cases very long), newest first on ties.
  const perCase = new Map<string, { n: number; at: string }>();
  for (const i of queue.items) {
    const c = perCase.get(i.case_id) ?? { n: 0, at: "" };
    perCase.set(i.case_id, { n: c.n + 1, at: i.created_at > c.at ? i.created_at : c.at });
  }
  const [caseId] = [...perCase.entries()].sort((x, y) => x[1].n - y[1].n || y[1].at.localeCompare(x[1].at))[0]!;
  await shoot(ana, "ops-case", `/ops/cases/${caseId}`, /^Case /);
  await shoot(ana, "ops-rules", "/ops/rules", /Rules/);

  const sam = await pageAs(browser, "sam.supervisor");
  await shoot(sam, "ops-audit", "/ops/audit", /Audit/);

  const dev = await pageAs(browser, "dev.data");
  await shoot(dev, "ops-analytics", "/ops/analytics", /Behaviour analytics/);
  await shoot(dev, "ops-recommendations", "/ops/recommendations", /Recommendation/);
  await shoot(dev, "ops-assistant", "/ops/assistant", /Assistant analytics/);
});
