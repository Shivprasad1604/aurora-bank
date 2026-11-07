import { expect, type Browser, type Page } from "@playwright/test";
import { apiAs, latestOtp, pageAs, typeOtp } from "./helpers";

/**
 * Start a ₹15,000 transfer to an existing active payee from a device first seen today (every
 * Playwright login is a new device): rule R012 and the model score it STEP_UP or HOLD. A STEP_UP
 * asks the safety questions and answering "yes" raises it to HOLD; after the OTP the transfer is
 * held for review either way.
 */
export async function heldTransfer(page: Page, payeeNames: string[]): Promise<void> {
  await page.goto("/app/transfer");
  // Pay from the account with the most money available (labels end "— ₹X available").
  const from = page.getByLabel("From account");
  await expect(from.locator("option").first()).toBeAttached();
  const accounts = await from.locator("option").allTextContents();
  const available = (t: string) => Number((/₹([\d,]+\.\d{2}) available/.exec(t)?.[1] ?? "0").replace(/,/g, ""));
  const richest = accounts.reduce((a, b) => (available(b) > available(a) ? b : a));
  await from.selectOption({ label: richest });
  await page.getByRole("region", { name: "New transfer" }).getByRole("button", { name: "Next" }).click();
  const select = page.getByLabel("Send to");
  const options = await select.locator("optgroup[label='Payees'] option").allTextContents();
  const label = options.find((o) => payeeNames.some((n) => o.startsWith(n)) && !o.includes("cooling"));
  expect(label, "an active payee").toBeTruthy();
  await select.selectOption({ label: label! });
  await page.getByRole("region", { name: "New transfer" }).getByRole("button", { name: "Next" }).click();
  await page.getByLabel("Amount (₹)").fill("15000");
  await page.getByRole("button", { name: "Review" }).click();
  const sent = Date.now();
  await page.getByRole("button", { name: /Confirm and send/ }).click();
  // STEP_UP asks the safety questions first; a HOLD band (higher score) goes straight to the OTP.
  const questions = page.getByText("A few safety questions.");
  const otp = page.getByText(/Enter the one-time password/);
  await expect(questions.or(otp)).toBeVisible({ timeout: 20_000 });
  if (await questions.isVisible()) {
    await page
      .getByRole("group", { name: /contact you unexpectedly/ })
      .getByLabel("Yes")
      .check();
    await page.getByRole("button", { name: "Submit answers" }).click();
  }
  await expect(otp).toBeVisible();
  await typeOtp(page, await latestOtp(page, sent));
  await expect(page.getByTestId("transfer-status")).toHaveText("On hold for a safety check", { timeout: 30_000 });
}

type Obj = Record<string, unknown>;

/** The customer's newest transfer of `amountMinor` (via their own BFF session). */
export async function newestTransfer(page: Page, amountMinor: number): Promise<Obj> {
  const { request } = await apiAs(page);
  let found: Obj | undefined;
  await expect
    .poll(async () => {
      const body = (await (await request.get("/api/transfers")).json()) as { items: Obj[] };
      found = body.items
        .filter((t) => (t["amount"] as Obj)["amount_minor"] === amountMinor)
        .sort((a, b) => String(b["created_at"]).localeCompare(String(a["created_at"])))[0];
      return found ? String(found["status"]) : "";
    })
    // Wait past the transient pre-decision states.
    .not.toMatch(/^(|INITIATED|RISK_SCORED|AWAITING_AUTH|AUTHORISED)$/);
  return found!;
}

/**
 * Assign to `staff` the alert whose case holds `transferId` (alerts are raised asynchronously
 * after a hold, and one case can gather several of a customer's transfers). Returns the case id.
 */
export async function assignCaseFor(staff: Page, transferId: string, customerMasked: string): Promise<string> {
  const { request, headers } = await apiAs(staff);
  let alert: Obj | undefined;
  await expect
    .poll(
      async () => {
        const queue = (await (await request.get("/api/ops/alerts")).json()) as { items: Obj[] };
        for (const item of queue.items.filter((a) => a["customer_masked"] === customerMasked)) {
          const view = (await (await request.get(`/api/ops/cases/${String(item["case_id"])}`)).json()) as {
            transfers?: Obj[];
          };
          if (view.transfers?.some((t) => t["id"] === transferId)) {
            alert = item;
            return true;
          }
        }
        return false;
      },
      { timeout: 30_000 },
    )
    .toBe(true);
  const assigned = await request.post(`/api/ops/alerts/${String(alert!["id"])}/assign`, { headers });
  expect(assigned.status(), await assigned.text()).toBe(200);
  return String(((await assigned.json()) as Obj)["case_id"]);
}

/**
 * The real risk engine may hold a payment (a Playwright login is always a new device, and the
 * hour of day counts). Journeys that are not about holds release it the way an analyst would:
 * assign the alert whose case holds this transfer, then RELEASE_PAYMENT on that transfer.
 */
export async function releaseHeld(browser: Browser, transferId: string, customerMasked: string): Promise<void> {
  const analyst = await pageAs(browser, "ana.analyst");
  const { request, headers } = await apiAs(analyst);
  const caseId = await assignCaseFor(analyst, transferId, customerMasked);
  const r = await request.post(`/api/ops/cases/${caseId}/actions`, {
    headers: { ...headers, "Idempotency-Key": crypto.randomUUID() },
    data: { action: "RELEASE_PAYMENT", params: { transfer_id: transferId } },
  });
  expect(r.status(), await r.text()).toBe(200);
  await analyst.close();
}

/** Answer every safety question "No" if the engine asks them (a STEP_UP), then continue. */
export async function answerSafetyQuestionsIfAsked(page: Page): Promise<void> {
  const questions = page.getByText("A few safety questions.");
  const otp = page.getByText(/Enter the one-time password/);
  await expect(questions.or(otp)).toBeVisible({ timeout: 20_000 });
  if (await questions.isVisible()) {
    for (const group of await page.getByRole("group").all()) {
      const no = group.getByLabel("No");
      if (await no.count()) await no.check();
    }
    await page.getByRole("button", { name: "Submit answers" }).click();
  }
  await expect(otp).toBeVisible();
}
