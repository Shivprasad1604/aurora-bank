import { expect, test } from "@playwright/test";
import { expectAccessible, login } from "./helpers";

test("[J1] login with MFA lands on the dashboard with balances in INR", async ({ page }) => {
  await login(page, "rahul.mehta");
  await expect(page).toHaveURL(/\/app$/);
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Hello, Rahul");
  await expect(page.getByTestId("total-balance")).toContainText("₹");
  await expect(page.getByRole("heading", { name: "Financial health" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Recommended for you" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Recent transactions" })).toBeVisible();
  await expectAccessible(page, "home");
  // Staff pages are not reachable for a customer.
  const r = await page.request.get("/api/ops/alerts");
  expect(r.status()).toBe(403);
});
