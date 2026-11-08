import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, createApi, data, errorInfoFrom, idempotencyKey, setCsrfRefresher, setCsrfToken } from "./index";

/** Records every request the generated client sends, answering with `reply`. */
function recordFetch(reply: (req: Request) => Response) {
  const seen: Request[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const req = input instanceof Request ? input : new Request(input, init);
      seen.push(req);
      return reply(req);
    }),
  );
  return seen;
}

const ok = (body: unknown) =>
  new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } });

afterEach(() => {
  vi.unstubAllGlobals();
  setCsrfToken(null);
  setCsrfRefresher(null);
});

describe("generated client runtime", () => {
  it("calls the BFF path for a service path and sends no CSRF header on reads", async () => {
    const seen = recordFetch(() => ok({ items: [] }));
    setCsrfToken("csrf-1");
    const api = createApi("http://bank.test");
    expect(data(await api.payments.GET("/v1/accounts"))).toEqual({ items: [] });
    expect(new URL(seen[0]!.url).pathname).toBe("/api/accounts");
    expect(seen[0]!.headers.get("X-CSRF-Token")).toBeNull();
    expect(seen[0]!.credentials).toBe("same-origin");
  });

  it("adds the CSRF header to mutations and sends the JSON body buffered", async () => {
    const seen = recordFetch(() => ok({ id: "t1" }));
    setCsrfToken("csrf-2");
    const api = createApi("http://bank.test");
    await api.payments.POST("/v1/transfers", {
      params: { header: { "Idempotency-Key": "k-1" } },
      body: {
        source_account_id: "00000000-0000-7000-8000-000000000001",
        payee_id: "00000000-0000-7000-8000-000000000002",
        amount: { amount_minor: 100, currency: "INR" },
        reference: "test",
      },
    });
    const req = seen[0]!;
    expect(new URL(req.url).pathname).toBe("/api/transfers");
    expect(req.headers.get("X-CSRF-Token")).toBe("csrf-2");
    expect(req.headers.get("Idempotency-Key")).toBe("k-1");
    expect(JSON.parse(await req.text())).toMatchObject({ amount: { amount_minor: 100, currency: "INR" } });
  });

  it("maps staff service paths to /api/ops", async () => {
    const seen = recordFetch(() => ok({ items: [], active_ruleset_version: 1 }));
    const api = createApi("http://bank.test");
    await api.risk.GET("/v1/rules");
    expect(new URL(seen[0]!.url).pathname).toBe("/api/ops/rules");
  });

  it("turns a problem response into an ApiError with the support reference", async () => {
    recordFetch(
      () =>
        new Response(JSON.stringify({ code: "INSUFFICIENT_FUNDS", detail: "Not enough money", trace_id: "ref-9" }), {
          status: 422,
          headers: { "content-type": "application/problem+json" },
        }),
    );
    const api = createApi("http://bank.test");
    const err = await api.payments.GET("/v1/accounts").catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err).toMatchObject({ status: 422, code: "INSUFFICIENT_FUNDS", referenceId: "ref-9" });
    expect(errorInfoFrom(err)).toEqual({ message: "Not enough money", referenceId: "ref-9" });
  });

  it("uses the trace header when an error has no JSON body", async () => {
    recordFetch(
      () =>
        new Response("upstream down", {
          status: 503,
          statusText: "Service Unavailable",
          headers: { "x-trace-id": "ref-1" },
        }),
    );
    const api = createApi("http://bank.test");
    const err = (await api.payments.GET("/v1/accounts").catch((e: unknown) => e)) as ApiError;
    expect(err.code).toBe("HTTP_503");
    expect(err.referenceId).toBe("ref-1");
  });

  it("data() rejects an empty result and errorInfoFrom hides non-API errors", () => {
    expect(() => data({})).toThrow(ApiError);
    expect(errorInfoFrom(new Error("boom"))).toEqual({
      message: "Something unexpected happened. Please try again.",
      referenceId: null,
    });
  });

  it("idempotency keys are unique UUIDs", () => {
    const a = idempotencyKey();
    expect(a).toMatch(/^[0-9a-f-]{36}$/);
    expect(idempotencyKey()).not.toBe(a);
  });

  it("refreshes a stale CSRF token once and replays the write with the same idempotency key", async () => {
    const csrfRefused = () =>
      new Response(JSON.stringify({ code: "FORBIDDEN", detail: "missing or invalid CSRF token" }), {
        status: 403,
        headers: { "content-type": "application/json" },
      });
    const seen = recordFetch((req) => (req.headers.get("X-CSRF-Token") === "new" ? ok({ id: "t9" }) : csrfRefused()));
    setCsrfToken("old");
    setCsrfRefresher(async () => "new");
    const api = createApi("http://bank.test");
    const res = await api.payments.POST("/v1/payees", {
      params: { header: { "Idempotency-Key": "k-9" } },
      body: { name: "A", kind: "INTERNAL" } as never,
    });
    expect(res.data).toEqual({ id: "t9" });
    expect(seen).toHaveLength(2);
    expect(seen[1]!.headers.get("Idempotency-Key")).toBe("k-9");
    expect(JSON.parse(await seen[1]!.text())).toEqual({ name: "A", kind: "INTERNAL" });
  });

  it("does not retry other 403s or when there is no session to refresh", async () => {
    const seen = recordFetch(
      () => new Response(JSON.stringify({ code: "FORBIDDEN", detail: "not allowed" }), { status: 403 }),
    );
    setCsrfToken("old");
    setCsrfRefresher(async () => "new");
    const api = createApi("http://bank.test");
    await expect(
      api.payments.POST("/v1/payees", { params: { header: { "Idempotency-Key": "k" } }, body: {} as never }),
    ).rejects.toBeInstanceOf(ApiError);
    expect(seen).toHaveLength(1);
  });
});
