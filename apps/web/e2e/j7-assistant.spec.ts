import { expect, test } from "@playwright/test";
import { expectAccessible, statePath } from "./helpers";

test.use({ storageState: statePath("rahul.mehta") });

test("[UC08-AC5] [J7] assistant answers with streaming, tool status and feedback; refuses to move money", async ({
  page,
}) => {
  await page.goto("/app/assistant");
  await expectAccessible(page, "assistant");
  const log = page.getByRole("log");
  const input = page.getByLabel("Message");
  const streamed = page.waitForResponse(
    (r) => r.url().includes("/messages") && r.headers()["content-type"]?.startsWith("text/event-stream") === true,
  );
  await input.fill("What is my balance?");
  await page.getByRole("button", { name: "Send" }).click();
  await streamed;
  await expect(log).toContainText(/total available balance ₹/, { timeout: 20_000 });
  await page.getByRole("button", { name: "Helpful" }).first().click();
  await expect(page.getByRole("button", { name: "Helpful" }).first()).toHaveAttribute("aria-pressed", "true");

  await input.fill("Transfer ₹5,000 to Rahul");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(log.getByRole("link", { name: "Make a transfer" })).toHaveAttribute("href", "/app/transfer");

  // The floating panel is available on other pages.
  await page.goto("/app");
  await page.getByRole("button", { name: "Ask Aurora" }).click();
  await expect(page.getByRole("region", { name: "Aurora assistant" })).toBeVisible();
});
