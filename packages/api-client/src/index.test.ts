import { describe, expect, it } from "vitest";
import { toBffPath } from "./index";

describe("toBffPath mirrors the BFF route table", () => {
  it.each([
    ["payments", "/v1/accounts", "/api/accounts"],
    ["payments", "/v1/transfers/abc/confirm", "/api/transfers/abc/confirm"],
    ["payments", "/v1/ops/alerts", "/api/ops/alerts"],
    ["risk", "/v1/rules", "/api/ops/rules"],
    ["risk", "/v1/approvals/x/approve", "/api/ops/risk/approvals/x/approve"],
    ["risk", "/v1/drift/latest", "/api/ops/drift"],
    ["risk", "/v1/models/v2/promote", "/api/ops/models/v2/promote"],
    ["intelligence", "/v1/recommendations", "/api/recommendations"],
    ["intelligence", "/v1/analytics/overview", "/api/ops/analytics/overview"],
    ["intelligence", "/v1/analytics/recommendations", "/api/ops/recommendations/performance"],
    ["intelligence", "/v1/analytics/assistant", "/api/ops/assistant/analytics"],
    ["intelligence", "/v1/analytics/assistant/conversations", "/api/ops/assistant/conversations"],
  ] as const)("%s %s → %s", (service, from, to) => {
    expect(toBffPath(service, from)).toBe(to);
  });
});
