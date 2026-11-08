/**
 * Typed clients for the browser. Types are generated from contracts/openapi (`make gen-client`);
 * calls use the services' documented paths and are rewritten to the BFF's `/api/*` proxy here,
 * so application code never hand-writes a URL. Cookies carry the session; mutations carry the
 * CSRF token from `/auth/me`. No tokens ever reach the browser.
 */
import createClient, { type Middleware } from "openapi-fetch";
import type { paths as BffPaths } from "./generated/bff";
import type { paths as IntelPaths } from "./generated/intelligence";
import type { paths as PaymentsPaths } from "./generated/payments-core";
import type { paths as RiskPaths } from "./generated/risk-engine";

export type { components as PaymentsSchemas } from "./generated/payments-core";
export type { components as IntelSchemas } from "./generated/intelligence";
export type { components as RiskSchemas } from "./generated/risk-engine";

export type Service = "payments" | "risk" | "intelligence";

// Service path prefix → BFF path prefix (mirrors services/bff/src/bff/routes.py).
const RULES: Record<Service, [RegExp, string][]> = {
  payments: [
    [/^\/v1\/ops\//, "/api/ops/"],
    [/^\/v1\//, "/api/"],
  ],
  risk: [
    [/^\/v1\/approvals/, "/api/ops/risk/approvals"],
    [/^\/v1\/drift\/latest$/, "/api/ops/drift"],
    [/^\/v1\//, "/api/ops/"],
  ],
  intelligence: [
    [/^\/v1\/analytics\/recommendations$/, "/api/ops/recommendations/performance"],
    [/^\/v1\/analytics\/assistant$/, "/api/ops/assistant/analytics"],
    [/^\/v1\/analytics\/assistant\/conversations$/, "/api/ops/assistant/conversations"],
    [/^\/v1\/analytics\//, "/api/ops/analytics/"],
    [/^\/v1\//, "/api/"],
  ],
};

export function toBffPath(service: Service, path: string): string {
  for (const [re, to] of RULES[service]) {
    if (re.test(path)) return path.replace(re, to);
  }
  return path;
}

/** RFC 9457 problem from the BFF or a service, with the support reference id. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    readonly detail: string,
    readonly referenceId: string | null,
    readonly body: Record<string, unknown> = {},
  ) {
    super(detail || code);
    this.name = "ApiError";
  }
}

let csrfToken: string | null = null;
export function setCsrfToken(token: string | null): void {
  csrfToken = token;
}

const MUTATING = new Set(["POST", "PUT", "PATCH", "DELETE"]);

/**
 * Returns a fresh CSRF token (re-reading /auth/me), or null when there is no session any more.
 * A tab keeps the token it loaded with; signing in again elsewhere changes the session's token,
 * so the first write from the old tab is refused. One refresh and retry fixes that.
 */
let csrfRefresher: (() => Promise<string | null>) | null = null;
export function setCsrfRefresher(fn: (() => Promise<string | null>) | null): void {
  csrfRefresher = fn;
}
/** The buffered body of each request we sent, so a refused write can be replayed once. */
const sentBodies = new WeakMap<Request, ArrayBuffer | undefined>();

function middleware(service: Service): Middleware {
  return {
    async onRequest({ request }) {
      const url = new URL(request.url);
      url.pathname = toBffPath(service, url.pathname);
      const headers = new Headers(request.headers);
      if (MUTATING.has(request.method) && csrfToken) headers.set("X-CSRF-Token", csrfToken);
      // Buffer the (small JSON) body: a streamed request body makes Chrome require HTTP/2
      // (ERR_ALPN_NEGOTIATION_FAILED on plain HTTP/1.1).
      const body = request.body ? await request.clone().arrayBuffer() : undefined;
      const sentBody = body && body.byteLength ? body : undefined;
      const outgoing = new Request(url.toString(), {
        method: request.method,
        headers,
        body: sentBody,
        credentials: "same-origin",
        signal: request.signal,
      });
      sentBodies.set(outgoing, sentBody);
      return outgoing;
    },
    async onResponse({ request, response: first }) {
      let response = first;
      if (response.status === 403 && MUTATING.has(request.method) && csrfRefresher && sentBodies.has(request)) {
        const text = await response.clone().text();
        if (/CSRF/i.test(text)) {
          const fresh = await csrfRefresher().catch(() => null);
          if (fresh) {
            setCsrfToken(fresh);
            const headers = new Headers(request.headers);
            headers.set("X-CSRF-Token", fresh);
            // Same Idempotency-Key header (kept in `headers`), so a payment cannot be doubled.
            response = await fetch(request.url, {
              method: request.method,
              headers,
              body: sentBodies.get(request),
              credentials: "same-origin",
              signal: request.signal,
            });
          }
        }
      }
      if (response.ok) return response;
      let body: Record<string, unknown> = {};
      try {
        body = (await response.clone().json()) as Record<string, unknown>;
      } catch {
        /* non-JSON error */
      }
      const ref = (body["trace_id"] as string | undefined) ?? response.headers.get("x-trace-id");
      throw new ApiError(
        response.status,
        String(body["code"] ?? `HTTP_${response.status}`),
        String(body["detail"] ?? body["title"] ?? response.statusText),
        ref ?? null,
        body,
      );
    },
  };
}

function client<P extends object>(service: Service, baseUrl: string) {
  const c = createClient<P>({ baseUrl, credentials: "same-origin" });
  c.use(middleware(service));
  return c;
}

export function createApi(baseUrl = typeof window === "undefined" ? "http://localhost" : window.location.origin) {
  return {
    payments: client<PaymentsPaths>("payments", baseUrl),
    risk: client<RiskPaths>("risk", baseUrl),
    intel: client<IntelPaths>("intelligence", baseUrl),
    auth: createClient<BffPaths>({ baseUrl, credentials: "same-origin" }),
  };
}

export type Api = ReturnType<typeof createApi>;

/** Unwrap an openapi-fetch result: errors are already thrown by the middleware. */
export function data<T>(r: { data?: T; error?: unknown }): T {
  if (r.data === undefined) throw new ApiError(500, "EMPTY_RESPONSE", "Empty response", null);
  return r.data;
}

export function idempotencyKey(): string {
  return crypto.randomUUID();
}

/** Plain-language message plus support reference id for any thrown error. */
export function errorInfoFrom(e: unknown): { message: string; referenceId: string | null } {
  if (e instanceof ApiError) return { message: e.detail || "The request failed.", referenceId: e.referenceId };
  return { message: "Something unexpected happened. Please try again.", referenceId: null };
}
