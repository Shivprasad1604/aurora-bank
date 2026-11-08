import { expect, test } from "@playwright/test";
import { apiAs, expectAccessible, fixtures, pageAs } from "./helpers";
import { assignCaseFor, heldTransfer } from "./stepup";

type Obj = Record<string, unknown>;

test("[UC10-AC2] [J4] step-up questionnaire → HOLD → an analyst releases the payment", async ({ browser }) => {
  const customer = await pageAs(browser, "priya.nair");
  await heldTransfer(customer, fixtures("priya.nair").external_payee_names);
  // This run's transfer: the newest held ₹15,000 (earlier runs may have left others on hold).
  const mine = await apiAs(customer);
  const transfers = (await (await mine.request.get("/api/transfers")).json()) as { items: Obj[] };
  const held = transfers.items
    .filter((t) => t["status"] === "HELD" && (t["amount"] as Obj)["amount_minor"] === 1_500_000)
    .sort((a, b) => String(b["created_at"]).localeCompare(String(a["created_at"])))[0];
  expect(held, "this run's held transfer").toBeTruthy();
  const transferId = String(held!["id"]);

  const analyst = await pageAs(browser, "ana.analyst");
  await analyst.goto("/ops/alerts");
  await expectAccessible(analyst, "alert queue");
  // The queue lists alerts with customers as initials only, until a reasoned reveal
  // (Priya Nair → "P. N."). A used stack can hold many alerts, so this run's alert may be on a
  // later page: the case is found by transfer id below.
  await expect(
    analyst
      .getByRole("row")
      // Row text runs cells together ("…greenM. I.…"), so no word boundary before the initial.
      .filter({ hasText: /[A-Z]\. [A-Z]\./ })
      .first(),
  ).toBeVisible({
    timeout: 30_000,
  });
  await expect(analyst.getByRole("table")).not.toContainText("Priya Nair");

  const caseId = await assignCaseFor(analyst, transferId, "P. N.");

  await analyst.goto(`/ops/cases/${caseId}`);
  await expect(analyst.getByRole("heading", { level: 1, name: /^Case / })).toBeVisible();
  await expectAccessible(analyst, "case view");
  // A case can gather several of this customer's transfers; act on this run's one.
  const picker = analyst.getByLabel("Transfer to act on");
  if (await picker.isVisible()) await picker.selectOption(transferId);
  await analyst.getByRole("button", { name: "Release held transfer" }).click();
  await analyst.getByRole("dialog").getByRole("button", { name: "Confirm" }).click();
  await expect(analyst.getByText(/Action completed|Sent for supervisor approval/).first()).toBeVisible();
  const timeline = analyst.getByRole("region", { name: "Case timeline" });
  await expect(
    timeline
      .getByRole("listitem")
      .filter({ hasText: "action executed" })
      .filter({ hasText: "Release held transfer" })
      .first(),
  ).toBeVisible();

  // This exact transfer leaves HOLD, and the customer's transfer page shows it.
  await expect
    .poll(async () => ((await (await mine.request.get(`/api/transfers/${transferId}`)).json()) as Obj)["status"], {
      timeout: 30_000,
    })
    .not.toBe("HELD");
  await customer.goto("/app/transfer");
  await expect(customer.getByRole("row").filter({ hasText: "₹15,000.00" }).first()).not.toContainText("held", {
    timeout: 30_000,
  });
});
