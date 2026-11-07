import { expect, test } from "@playwright/test";
import { expectAccessible, pageAs } from "./helpers";

test("[UC09-AC6] [J8] analyst drafts a rule → backtest → submit; a supervisor approves", async ({ browser }) => {
  const key = `R${Math.floor(500 + Math.random() * 499)}`;
  const analyst = await pageAs(browser, "ana.analyst");
  await analyst.goto("/ops/rules");
  await expectAccessible(analyst, "rules");
  await analyst.getByLabel("Rule key").fill(key);
  await analyst.getByLabel("Name").fill(`E2E large first payment ${key}`);
  await analyst.getByRole("button", { name: "Save draft" }).click();
  await expect(analyst.getByText(/Draft saved/).first()).toBeVisible();
  const row = analyst.getByRole("row").filter({ hasText: `${key} v` });
  await row.getByRole("button", { name: `Backtest ${key}` }).click();
  await expect(row).toContainText(/alerts \d+ → \d+/, { timeout: 60_000 });
  await row.getByRole("button", { name: `Submit ${key}` }).click();
  await expect(row).toContainText("pending approval");

  // Maker-checker: the analyst cannot decide; the supervisor can.
  const sup = await pageAs(browser, "sam.supervisor");
  await sup.goto("/ops/rules");
  await sup.getByRole("tab", { name: "Approvals" }).click();
  await expectAccessible(sup, "approvals");
  const req = sup.getByRole("row").filter({ hasText: key }).first();
  await expect(req).toBeVisible();
  await req.getByRole("button", { name: "Approve" }).click();
  await expect(sup.getByText("Approved.").first()).toBeVisible();
  await sup.getByRole("tab", { name: "Rules" }).click();
  await expect(
    sup
      .getByRole("row")
      .filter({ hasText: `${key} v` })
      .first(),
  ).toContainText("active");
});
