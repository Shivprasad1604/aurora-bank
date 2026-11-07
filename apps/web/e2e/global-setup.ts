import { chromium, type FullConfig } from "@playwright/test";
import { existsSync, mkdirSync, statSync } from "node:fs";
import { AUTH_DIR, login, statePath } from "./helpers";

/** Sign every journey's user in once (password + TOTP) and keep the BFF session cookie. */
export const USERS = [
  "asha.verma",
  "rahul.mehta",
  "meera.iyer",
  "vikram.singh",
  "priya.nair",
  "arjun.rao",
  "ana.analyst",
  "sam.supervisor",
  "dev.data",
  "carl.compliance",
];

const STAFF = new Set(["ana.analyst", "sam.supervisor", "dev.data", "carl.compliance"]);

export default async function globalSetup(config: FullConfig): Promise<void> {
  const baseURL = config.projects[0]?.use.baseURL ?? "http://localhost:8000";
  mkdirSync(AUTH_DIR, { recursive: true });
  const browser = await chromium.launch();
  for (const user of USERS) {
    // Reuse a session saved in the last 10 minutes (BFF idle timeout is longer).
    if (existsSync(statePath(user)) && Date.now() - statSync(statePath(user)).mtimeMs < 10 * 60_000) continue;
    const ctx = await browser.newContext({ baseURL });
    const page = await ctx.newPage();
    await login(page, user, STAFF.has(user) ? "/ops" : "/app");
    await ctx.storageState({ path: statePath(user) });
    await ctx.close();
  }
  await browser.close();
}
