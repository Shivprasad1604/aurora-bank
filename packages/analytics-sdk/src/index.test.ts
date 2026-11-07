// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from "vitest";
import { Analytics, type CollectEvent, normalisePage } from "./index";

function setup(consent = true) {
  const sent: CollectEvent[][] = [];
  const beacons: CollectEvent[][] = [];
  let t = 1_700_000_000_000;
  let granted = consent;
  const a = new Analytics({
    transport: {
      post: async (e) => {
        sent.push(e);
      },
      beacon: (e) => {
        beacons.push(e);
        return true;
      },
    },
    hasConsent: () => granted,
    now: () => t,
    storage: sessionStorage,
  });
  return {
    a,
    sent,
    beacons,
    tick: (ms: number) => (t += ms),
    setConsent: (v: boolean) => (granted = v),
  };
}

beforeEach(() => {
  sessionStorage.clear();
  vi.useRealTimers();
});

describe("analytics SDK", () => {
  it("sends nothing without ANALYTICS consent", async () => {
    const { a, sent } = setup(false);
    a.track("click", { element_id: "add-payee" });
    await a.flush();
    expect(sent).toEqual([]);
  });

  it("batches 20 events per request", async () => {
    const { a, sent } = setup();
    for (let i = 0; i < 25; i++) a.track("click", { element_id: "btn" });
    await a.flush();
    expect(sent.map((b) => b.length)).toEqual([20, 5]);
  });

  it("flushes after 5 seconds", async () => {
    vi.useFakeTimers();
    const { a, sent } = setup();
    a.track("page_view");
    expect(sent).toHaveLength(0);
    await vi.advanceTimersByTimeAsync(5000);
    expect(sent).toHaveLength(1);
  });

  it("drops non-allow-listed keys and PII-like values", async () => {
    const { a, sent } = setup();
    a.track("click", {
      element_id: "9453197648",
      properties: {
        variant: "a@b.com",
        referrer_page: "/app/payees",
        position: 2,
        // @ts-expect-error unknown keys are rejected at compile time and dropped at runtime
        name: "Asha Verma",
      },
    });
    await a.flush();
    const e = sent[0]![0]!;
    expect(e.element_id).toBeUndefined();
    expect(e.properties).toEqual({ referrer_page: "/app/payees", position: 2 });
    expect(JSON.stringify(e)).not.toMatch(/Asha|9453197648|@/);
  });

  it("keeps a session for 30 minutes of activity, then rotates", () => {
    const { a, tick } = setup();
    const first = a.sessionId();
    tick(29 * 60 * 1000);
    expect(a.sessionId()).toBe(first);
    tick(31 * 60 * 1000);
    expect(a.sessionId()).not.toBe(first);
  });

  it("beacons the queue on unload and drops it when consent is gone", () => {
    const { a, beacons, setConsent } = setup();
    a.track("page_view");
    a.unload();
    expect(beacons).toHaveLength(1);
    a.track("page_view");
    setConsent(false);
    a.unload();
    expect(beacons).toHaveLength(1);
  });

  it("strips identifiers from pages", () => {
    expect(normalisePage("/app/transfers/0198f1f1-9c40-7b28-8607-006d4ce4e07a")).toBe("/app/transfers/id");
    expect(normalisePage("/elsewhere")).toBe("/app");
  });
});
