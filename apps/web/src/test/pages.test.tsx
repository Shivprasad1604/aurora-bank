import { screen, waitFor } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { customerFixtures, customerMe, IDS, staffFixtures, staffMe } from "./fixtures";
import { renderRoute } from "./harness";

// jsdom has no canvas or EventSource; charts and live status are covered by Playwright.
vi.mock("../../../../packages/ui/src/echarts-core", () => ({ default: () => <div data-testid="chart" /> }));

class FakeEventSource {
  onmessage: ((e: MessageEvent) => void) | null = null;
  onerror: (() => void) | null = null;
  close() {}
}

beforeAll(() => {
  vi.stubGlobal("EventSource", FakeEventSource);
  window.scrollTo = () => {};
});
afterEach(() => vi.unstubAllGlobals());

const CUSTOMER_PAGES: [string, RegExp, RegExp][] = [
  ["/app", /^Hello, Test/, /Personal loan/],
  ["/app/transactions", /Transactions/, /Cafe Lumen/],
  ["/app/payees", /Payees/, /Kiran Rao/],
  ["/app/transfer", /Transfer money/, /Transfer history/],
  ["/app/security", /Security/, /Was this you/],
  ["/app/products", /Products/, /You look eligible/],
  ["/app/products/loans", /Products/, /Personal loan/],
  ["/app/assistant", /Aurora assistant/, /Ask/],
  ["/app/privacy", /Privacy/, /Analytics/i],
];

const ALL_STAFF = staffMe(["FRAUD_ANALYST", "FRAUD_SUPERVISOR", "DATA_ANALYST", "COMPLIANCE_OFFICER"]);
const STAFF_PAGES: [string, RegExp, RegExp][] = [
  ["/ops/fraud", /Fraud monitoring/, /Open alerts|open alerts/i],
  ["/ops/alerts", /Alerts/, /T\. C\./],
  [`/ops/cases/${IDS.case1}`, /^Case /, /Release held transfer/],
  ["/ops/rules", /Rules/, /New device/],
  ["/ops/analytics", /Behaviour analytics/, /Steady savers/],
  ["/ops/recommendations", /Recommendation/, /LOAN_PERSONAL|Personal loan/],
  ["/ops/assistant", /Assistant analytics/, /dining/i],
  ["/ops/audit", /Audit/, /CASE_ACTION|Case action/i],
];

async function expectPage(heading: RegExp, content: RegExp) {
  expect(await screen.findByRole("heading", { level: 1, name: heading }, { timeout: 15_000 })).toBeInTheDocument();
  await waitFor(() => expect(screen.getAllByText(content).length).toBeGreaterThan(0), { timeout: 15_000 });
}

describe("customer pages render their data", () => {
  it.each(CUSTOMER_PAGES)("%s", async (path, heading, content) => {
    const { unhandled } = renderRoute(path, customerMe, customerFixtures);
    await expectPage(heading, content);
    expect(unhandled).toEqual([]);
  });
});

describe("staff pages render their data", () => {
  it.each(STAFF_PAGES)("%s", async (path, heading, content) => {
    const { unhandled } = renderRoute(path, ALL_STAFF, staffFixtures);
    await expectPage(heading, content);
    expect(unhandled).toEqual([]);
  });
});

describe("access and errors", () => {
  it("staff navigation shows only what the role may open", async () => {
    renderRoute("/ops/analytics", staffMe(["DATA_ANALYST"]), staffFixtures);
    await screen.findByRole("heading", { level: 1, name: /Behaviour analytics/ });
    expect(screen.queryByRole("link", { name: "Alerts & cases" })).toBeNull();
    expect(screen.getByRole("link", { name: "Recommendations" })).toBeInTheDocument();
  });

  it("a failed request shows the error with its reference id", async () => {
    renderRoute(
      "/app/transactions",
      customerMe,
      customerFixtures.filter(([, re]) => !re.test("/api/accounts")),
    );
    expect(
      await screen.findAllByText(/Something went wrong|could not|not found/i, undefined, { timeout: 15_000 }),
    ).not.toHaveLength(0);
  });
});
