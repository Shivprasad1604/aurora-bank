// Lighthouse gate for the web app (SPEC §22: LCP < 2 s, performance ≥ 85, accessibility ≥ 95).
//
// Runs against the built app behind nginx (`make up`, http://localhost:8000) with a real session:
// the signed-in cookie comes from the Playwright storage states written by e2e/global-setup.ts
// (`make e2e` first, or `npx playwright test e2e/j1*`). Desktop preset: Aurora Bank's web app is the
// desktop channel; the mobile app is out of scope (SPEC §2).
//
// Usage: node scripts/lighthouse.mjs [baseUrl]
import { readFileSync, mkdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { launch } from "chrome-launcher";
import lighthouse from "lighthouse";
import desktop from "lighthouse/core/config/desktop-config.js";
import { chromium } from "@playwright/test";

const here = dirname(fileURLToPath(import.meta.url));
const BASE = process.argv[2] ?? "http://localhost:8000";
const THRESHOLDS = { performance: 85, accessibility: 95, lcpMs: 2000 };
const only = process.env.LH_ONLY;
const ALL_PAGES = [
  { user: "arjun.rao", path: "/app" },
  { user: "arjun.rao", path: "/app/transactions" },
  { user: "arjun.rao", path: "/app/transfer" },
  { user: "sam.supervisor", path: "/ops/fraud" },
  { user: "sam.supervisor", path: "/ops/alerts" },
  { user: "dev.data", path: "/ops/analytics" },
];
const PAGES = only ? ALL_PAGES.filter((p) => p.path === only) : ALL_PAGES;

function cookieHeader(user) {
  const state = JSON.parse(readFileSync(join(here, "..", "e2e", ".auth", `${user}.json`), "utf8"));
  return state.cookies.map((c) => `${c.name}=${c.value}`).join("; ");
}

const chrome = await launch({
  chromePath: chromium.executablePath(),
  chromeFlags: ["--headless=new", "--no-sandbox", "--disable-gpu"],
});
const out = join(here, "..", "lighthouse-report");
mkdirSync(out, { recursive: true });
const failures = [];
try {
  for (const { user, path } of PAGES) {
    const result = await lighthouse(
      `${BASE}${path}`,
      {
        port: chrome.port,
        output: "html",
        onlyCategories: ["performance", "accessibility"],
        extraHeaders: { Cookie: cookieHeader(user) },
        logLevel: "error",
      },
      desktop,
    );
    const lhr = result.lhr;
    if (lhr.finalDisplayedUrl.includes("/auth/") || lhr.finalDisplayedUrl.includes(":8081")) {
      throw new Error(`${path}: redirected to login; refresh e2e/.auth by running the journeys first`);
    }
    const perf = Math.round(lhr.categories.performance.score * 100);
    const a11y = Math.round(lhr.categories.accessibility.score * 100);
    const lcp = Math.round(lhr.audits["largest-contentful-paint"].numericValue);
    const ok = perf >= THRESHOLDS.performance && a11y >= THRESHOLDS.accessibility && lcp < THRESHOLDS.lcpMs;
    console.log(`${ok ? "PASS" : "FAIL"} ${path} (${user}): performance ${perf}, accessibility ${a11y}, LCP ${lcp} ms`);
    writeFileSync(join(out, `${path.replace(/\//g, "_") || "_root"}.html`), result.report);
    if (!ok) {
      failures.push(path);
      const m = (id) => lhr.audits[id].displayValue;
      console.log(
        `     FCP ${m("first-contentful-paint")} · TBT ${m("total-blocking-time")} · CLS ${m("cumulative-layout-shift")} · SI ${m("speed-index")}`,
      );
    }
  }
} finally {
  await chrome.kill();
}
if (failures.length) {
  console.error(`Lighthouse thresholds not met: ${failures.join(", ")} (reports in lighthouse-report/)`);
  process.exit(1);
}
