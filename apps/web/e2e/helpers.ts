import AxeBuilder from "@axe-core/playwright";
import { expect, type APIRequestContext, type Browser, type Page } from "@playwright/test";
import { authenticator } from "otplib";
import { existsSync, readFileSync } from "node:fs";
import { execFileSync } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, "../../..");
export const AUTH_DIR = path.join(here, ".auth");

export interface Cred {
  username: string;
  password: string;
  totp_base32: string;
  roles: string[];
}
export interface Account {
  name: string;
  account_number: string;
  bank_code: string;
}
export interface UserFixtures {
  display_name: string;
  internal: Account[];
  external: Account[];
  external_payee_names: string[];
}

export function credentials(): Cred[] {
  return JSON.parse(readFileSync(path.join(root, "infra/keycloak/dev-credentials.json"), "utf-8")) as Cred[];
}

export function fixtures(user: string): UserFixtures {
  const all = JSON.parse(readFileSync(path.join(here, ".fixtures.json"), "utf-8")) as Record<string, UserFixtures>;
  return all[user]!;
}

export function statePath(user: string): string {
  return path.join(AUTH_DIR, `${user}.json`);
}

/** Full password + TOTP login through Keycloak's pages, as a person would. */
export async function login(page: Page, user: string, returnTo = "/app"): Promise<void> {
  const cred = credentials().find((c) => c.username === user);
  if (!cred) throw new Error(`no credentials for ${user}`);
  await page.goto(`/auth/login?return_to=${encodeURIComponent(returnTo)}`);
  await page.locator("#username").fill(cred.username);
  await page.locator("#password").fill(cred.password);
  await page.locator("#kc-login").click();
  for (let attempt = 0; attempt < 2; attempt++) {
    await page.locator("#otp").fill(authenticator.generate(cred.totp_base32));
    await page.locator("#kc-login").click();
    try {
      await page.waitForURL((u) => u.pathname.startsWith("/app") || u.pathname.startsWith("/ops"), { timeout: 10_000 });
      return;
    } catch {
      // Keycloak refuses a code already used in this 30 s window: wait for the next one.
      await page.waitForTimeout(31_000 - (Date.now() % 30_000));
    }
  }
  throw new Error(`login failed for ${user}`);
}

export async function pageAs(browser: Browser, user: string): Promise<Page> {
  if (!existsSync(statePath(user))) throw new Error(`run global setup first (${user})`);
  const ctx = await browser.newContext({ storageState: statePath(user) });
  return ctx.newPage();
}

/** WCAG 2.2 AA scan: no serious or critical violations (SPEC 4). */
export async function expectAccessible(page: Page, label: string): Promise<void> {
  await page.waitForLoadState("networkidle");
  const results = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
    .analyze();
  const bad = results.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  expect(
    bad.map((v) => `${v.id}: ${v.help} (${v.nodes.length}) ${v.nodes[0]?.target.join(" ")}`),
    label,
  ).toEqual([]);
}

/** Latest dev OTP for the signed-in customer (dev-only inbox, VITE_ENV=dev). */
export async function latestOtp(page: Page, after: number): Promise<string> {
  for (let i = 0; i < 20; i++) {
    const r = await page.request.get("/api/dev/otp-inbox");
    const body = (await r.json()) as { items: { code: string; at: number }[] };
    const fresh = body.items.find((x) => x.at * 1000 >= after - 2000);
    if (fresh) return fresh.code;
    await page.waitForTimeout(500);
  }
  throw new Error("no OTP arrived");
}

export async function typeOtp(page: Page, code: string): Promise<void> {
  const boxes = page.getByRole("textbox", { name: /Digit \d of 6/ });
  for (let i = 0; i < 6; i++) await boxes.nth(i).fill(code[i]!);
}

/** CSRF-protected API call with the page's session (staff setup/cleanup steps). */
export async function apiAs(page: Page): Promise<{ request: APIRequestContext; headers: Record<string, string> }> {
  const me = (await (await page.request.get("/auth/me")).json()) as { csrf_token: string };
  return { request: page.request, headers: { "X-CSRF-Token": me.csrf_token } };
}

export async function serviceToken(): Promise<string> {
  const r = await fetch("http://localhost:8081/realms/aurora/protocol/openid-connect/token", {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({
      grant_type: "client_credentials",
      client_id: "pbip-workers",
      client_secret: process.env.PBIP_WORKERS_CLIENT_SECRET ?? "change-me-workers-secret",
    }),
  });
  return ((await r.json()) as { access_token: string }).access_token;
}

export async function setNetwork(behaviour: Record<string, number>): Promise<void> {
  const token = await serviceToken();
  const r = await fetch("http://localhost:8001/mock-network/v1/admin/behaviour", {
    method: "POST",
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: JSON.stringify(behaviour),
  });
  if (!r.ok) throw new Error(`network behaviour: ${r.status}`);
}

/** Rows from the local stack's Postgres (admin role from infra/compose/.env), tab-separated. */
export function sql(query: string): string[][] {
  const env = readFileSync(path.join(root, "infra/compose/.env"), "utf8");
  const user = /^POSTGRES_USER=(.+)$/m.exec(env)?.[1]?.trim() ?? "pbip_admin";
  const out = execFileSync(
    "docker",
    ["exec", "pbip-postgres-1", "psql", "-U", user, "-d", "pbip", "-AtF", "\t", "-c", query],
    {
      encoding: "utf8",
    },
  );
  return out
    .trim()
    .split("\n")
    .filter(Boolean)
    .map((l) => l.split("\t"));
}
