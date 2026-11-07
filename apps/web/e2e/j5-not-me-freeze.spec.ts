import { expect, test } from "@playwright/test";
import { apiAs, expectAccessible, fixtures, pageAs } from "./helpers";
import { heldTransfer } from "./stepup";

test("[UC10-AC1] [J5] answering “No, this wasn't me” freezes outgoing payments", async ({ browser }) => {
  const customer = await pageAs(browser, "meera.iyer");
  await heldTransfer(customer, fixtures("meera.iyer").external_payee_names);

  await customer.goto("/app/security");
  await expectAccessible(customer, "security centre");
  const alert = customer
    .getByRole("listitem")
    .filter({ hasText: "₹15,000.00" })
    .filter({ has: customer.getByRole("button", { name: "No, this wasn't me" }) })
    .first();
  await expect(alert).toBeVisible({ timeout: 60_000 }); // raised asynchronously; the list refreshes
  await alert.getByRole("button", { name: "No, this wasn't me" }).click();
  await expect(customer.getByText("Outgoing payments are frozen.").first()).toBeVisible({ timeout: 10_000 });

  // Cleanup so the demo customer can pay again: a supervisor unfreezes through the case.
  const sup = await pageAs(browser, "sam.supervisor");
  const { request, headers } = await apiAs(sup);
  const queue = (await (await request.get("/api/ops/alerts")).json()) as {
    items: { case_id: string; amount: { amount_minor: number }; customer_masked: string }[];
  };
  const item = queue.items.find((a) => a.amount.amount_minor === 1_500_000 && a.customer_masked === "M. I.");
  expect(item, "case for the frozen customer").toBeTruthy();
  const r = await request.post(`/api/ops/cases/${item!.case_id}/actions`, {
    headers: { ...headers, "Idempotency-Key": crypto.randomUUID() },
    data: { action: "UNFREEZE", params: {} },
  });
  expect(r.status(), await r.text()).toBe(200);
});
