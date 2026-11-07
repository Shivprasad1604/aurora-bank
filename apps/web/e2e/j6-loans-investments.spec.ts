import { expect, test } from "@playwright/test";
import { expectAccessible, statePath } from "./helpers";

test.use({ storageState: statePath("vikram.singh") });

test("[UC12-AC4] [J6] EMI, eligibility and apply; risk profile → suitable investments", async ({ page }) => {
  await page.goto("/app/products");
  await expect(page.getByRole("tab", { name: "Loans" })).toHaveAttribute("aria-selected", "true");
  await page.getByLabel("Loan", { exact: true }).selectOption({ label: "Aurora Personal Loan — 11.99%" });
  await page.getByLabel("Amount (₹)").fill("100000");
  const tenure = page.getByLabel(/Tenure/);
  await tenure.fill("12");
  // Reference EMI from the formula (₹1,00,000 at 11.99% for 12 months), rounded to the paisa.
  const r = 1199 / 120000;
  const f = Math.pow(1 + r, 12);
  const emi = Math.round((10_000_000 * r * f) / (f - 1));
  const expected = `₹${Math.trunc(emi / 100).toLocaleString("en-IN")}.${String(emi % 100).padStart(2, "0")}`;
  await expect(page.getByTestId("emi")).toHaveText(expected);
  await expectAccessible(page, "products / loans");
  await page.getByText(/Repayment schedule/).click();
  await expect(page.getByRole("table", { name: "Amortisation schedule" })).toBeVisible();
  const apply = page.getByRole("button", { name: /^Apply for/ });
  if (await apply.isEnabled()) {
    await apply.click();
    await expect(page.getByText("Application submitted.").first()).toBeVisible();
    await expect(
      page
        .getByRole("table", { name: /Loan applications/ })
        .or(page.getByText("LN-PERSONAL"))
        .first(),
    ).toBeVisible();
  } else {
    await expect(page.getByText(/doesn't fit our lending rules/)).toBeVisible();
  }

  await page.getByRole("tab", { name: "Investments" }).click();
  const retake = page.getByRole("button", { name: "Retake" });
  const submitBtn = page.getByRole("button", { name: "See my profile" });
  await expect(retake.or(submitBtn)).toBeVisible();
  if (await retake.isVisible()) await retake.click();
  // Answer the most cautious option in each of the 8 questions.
  const questions = page.locator("form fieldset");
  await expect(questions).toHaveCount(8);
  for (let i = 0; i < 8; i++) await questions.nth(i).getByRole("radio").first().check();
  await page.getByRole("button", { name: "See my profile" }).click();
  await expect(page.getByTestId("risk-category")).toHaveText("conservative");
  await expect(page.getByText(/not investment advice/).first()).toBeVisible();
  // Conservative → only capital-protected (risk 1) products are offered.
  const cards = page.getByRole("article");
  const count = await cards.count();
  expect(count).toBeGreaterThan(0);
  for (let i = 0; i < count; i++) await expect(cards.nth(i)).toContainText("Risk 1/5");
  await expectAccessible(page, "products / investments");
});
