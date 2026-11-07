import { expect, test } from "@playwright/test";
import { fixtures, latestOtp, setNetwork, statePath, typeOtp } from "./helpers";
import { answerSafetyQuestionsIfAsked, newestTransfer, releaseHeld } from "./stepup";

test.use({ storageState: statePath("meera.iyer") });

const DEFAULTS = { reject_rate: 0.02, timeout_rate: 0.01, settle_delay_min_s: 2, settle_delay_max_s: 15 };

test.afterAll(async () => {
  await setNetwork(DEFAULTS);
});

test("[UC04-AC6] [J3] an external transfer rejected by the receiving bank is reversed and shown live", async ({
  page,
  browser,
}) => {
  await setNetwork({ reject_rate: 1, timeout_rate: 0, settle_delay_min_s: 1, settle_delay_max_s: 2 });
  const names = fixtures("meera.iyer").external_payee_names;
  await page.goto("/app/transfer");
  await page.getByRole("region", { name: "New transfer" }).getByRole("button", { name: "Next" }).click();
  const select = page.getByLabel("Send to");
  const options = await select.locator("optgroup[label='Payees'] option").allTextContents();
  const label = options.find((o) => names.some((n) => o.startsWith(n)) && !o.includes("cooling"));
  expect(label, "an active external payee").toBeTruthy();
  await select.selectOption({ label: label! });
  await page.getByRole("region", { name: "New transfer" }).getByRole("button", { name: "Next" }).click();
  await page.getByLabel("Amount (₹)").fill("1234");
  await page.getByRole("button", { name: "Review" }).click();
  await expect(page.getByText(/₹2.50 under ₹10,000/)).toBeVisible();
  const sent = Date.now();
  await page.getByRole("button", { name: /Confirm and send ₹1,234.00/ }).click();
  await answerSafetyQuestionsIfAsked(page);
  await expect(page.getByText(/fee ₹2.50/)).toBeVisible();
  await typeOtp(page, await latestOtp(page, sent));
  // If the real engine held it (new device, hour of day), an analyst releases it; the live
  // status stream stays open through the hold, so the page still updates by itself.
  const transfer = await newestTransfer(page, 1234_00);
  if (transfer["status"] === "HELD") await releaseHeld(browser, String(transfer["id"]), "M. I.");
  await expect(page.getByTestId("transfer-status")).toHaveText(/Returned by the receiving bank/, { timeout: 60_000 });

  // The history shows the reversal with its timeline.
  await page.reload();
  await page.getByRole("row").filter({ hasText: "reversed" }).first().click();
  await expect(page.getByRole("heading", { name: "Status timeline" })).toBeVisible();
  await expect(page.getByText(/Returned by the receiving bank/).first()).toBeVisible();
});
