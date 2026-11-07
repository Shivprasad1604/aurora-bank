import { expect, test, type Page } from "@playwright/test";
import { pageAs, sql } from "./helpers";

/**
 * The numbers a data analyst *sees* on Behaviour analytics equal SQL reference queries over the
 * stack's database (UC11-AC4 end to end; the API-level check lives in the intelligence service
 * tests). Reference queries are written independently of the views the service reads.
 */
const num = (s: string) => Number(s.replace(/[^\d.-]/g, ""));

async function funnelFromUi(page: Page): Promise<{ initiated: number; completed: number }> {
  await page.reload();
  const card = page.getByRole("region", { name: /transfers complete/ });
  await card.getByRole("button", { name: "View as table" }).click();
  const cell = async (stage: string) =>
    num(
      (await card
        .getByRole("row")
        .filter({ has: page.getByRole("rowheader", { name: stage }) })
        .getByRole("cell")
        .innerText()) ?? "",
    );
  return { initiated: await cell("Initiated"), completed: await cell("Completed") };
}

test("[UC11-AC4] behaviour analytics shows the numbers the SQL reference queries give", async ({ browser }) => {
  const page = await pageAs(browser, "dev.data");
  await page.goto("/ops/analytics");
  await expect(page.getByRole("heading", { level: 1, name: "Behaviour analytics" })).toBeVisible();

  // Transfer funnel. Facts arrive by event, so compare a fresh UI read with a fresh query.
  await expect
    .poll(
      async () => {
        const [ref] = sql(
          "SELECT count(*), count(*) FILTER (WHERE final_status = 'COMPLETED') FROM intel.transfer_facts",
        );
        const ui = await funnelFromUi(page);
        return [ui.initiated - Number(ref![0]), ui.completed - Number(ref![1])];
      },
      { timeout: 30_000 },
    )
    .toEqual([0, 0]);

  // Segment sizes, by the names the page shows.
  const ref = new Map(
    sql(`SELECT s.name, count(*) FROM intel.behaviour_profiles p
         JOIN intel.segments s ON s.code = p.segment_code GROUP BY 1`).map(([name, n]) => [name!, Number(n)]),
  );
  expect(ref.size, "segmentation has run").toBeGreaterThan(0);
  const table = page.getByRole("table", { name: "Customer segments" });
  const shown = new Map<string, number>();
  for (const row of await table.getByRole("row").all()) {
    const cells = row.getByRole("cell");
    if ((await cells.count()) < 2) continue;
    const name = (await cells.nth(0).locator("strong").innerText()).trim();
    shown.set(name, num(await cells.nth(1).innerText()));
  }
  expect(shown).toEqual(ref);
});
