import { expect, test } from "@playwright/test";
import { answerSafetyQuestionsIfAsked } from "./stepup";
import { apiAs, expectAccessible, fixtures, latestOtp, statePath, typeOtp } from "./helpers";

test.use({ storageState: statePath("asha.verma") });

test("[UC05-AC2] [J2] add a payee with a name match, confirm with OTP, then pay them internally", async ({ page }) => {
  const f = fixtures("asha.verma");
  // Earlier runs may already have added some candidates: pick one that is not a payee yet.
  const { request } = await apiAs(page);
  const existing = (
    (await (await request.get("/api/payees")).json()) as { items: { last4: string; status: string }[] }
  ).items
    .filter((p) => p.status !== "DELETED")
    .map((p) => p.last4);
  const fresh = f.internal.filter((c) => !existing.includes(c.account_number.slice(-4)));
  expect(fresh.length, "an internal account that is not yet a payee (re-seed if exhausted)").toBeGreaterThan(0);
  const target = fresh[Math.floor(Math.random() * fresh.length)]!;

  await page.goto("/app/payees");
  await expectAccessible(page, "payees");
  await page.getByRole("button", { name: "Add payee" }).click();
  await page.getByLabel("Name on the account").fill(target.name);
  await page.getByLabel("Account number").fill(target.account_number);
  await page.getByLabel("IFSC code").fill(target.bank_code);
  await page.getByRole("button", { name: "Check name" }).click();
  await expect(page.getByText("Name matches the account.")).toBeVisible();
  const before = Date.now();
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByText(/sent a one-time password/)).toBeVisible();
  await typeOtp(page, await latestOtp(page, before));
  await expect(page.getByText(/Payee added. For your safety/)).toBeVisible();
  await expect(page.getByRole("row", { name: new RegExp(target.name) }).first()).toContainText("cooling");

  // Internal transfer of ₹500 to the new payee (within the ₹50,000 cooling cap).
  await page.goto("/app/transfer");
  await page.getByRole("region", { name: "New transfer" }).getByRole("button", { name: "Next" }).click();
  await page
    .getByLabel("Send to")
    .selectOption({ label: `${target.name} ••${target.account_number.slice(-4)} (cooling period)` });
  await page.getByRole("region", { name: "New transfer" }).getByRole("button", { name: "Next" }).click();
  await page.getByLabel("Amount (₹)").fill("500");
  await page.getByLabel("Reference (optional)").fill("E2E lunch");
  await page.getByRole("button", { name: "Review" }).click();
  await expect(page.getByText("Check the details")).toBeVisible();
  await expect(page.getByText("Free")).toBeVisible();
  const sent = Date.now();
  await page.getByRole("button", { name: /Confirm and send ₹500.00/ }).click();
  // A new device can draw a STEP_UP from the real risk engine; honest "No" answers continue.
  await answerSafetyQuestionsIfAsked(page);
  await typeOtp(page, await latestOtp(page, sent));
  await expect(page.getByTestId("transfer-status")).toHaveText("Completed", { timeout: 20_000 });
  await expectAccessible(page, "transfer");
});
