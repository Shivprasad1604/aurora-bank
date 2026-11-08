import { ToastProvider } from "@aurora/ui";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { AnalyticsProvider } from "../lib/session";
import { routes } from "../router";
import type { Fixture } from "./fixtures";

export interface Served {
  method: string;
  path: string;
  body: unknown;
}

/**
 * Mount the real route table at `path` with `fetch` answered from fixtures. Requests without a
 * fixture get a 404 problem and are listed in `unhandled`, so tests can insist on full coverage.
 */
export function renderRoute(path: string, me: unknown, fixtures: Fixture[]) {
  const unhandled: string[] = [];
  const served: Served[] = [];
  const setHandler = (globalThis as { __setFetchHandler?: (h: typeof handler) => void }).__setFetchHandler!;
  const handler = async (input: RequestInfo | URL, init?: RequestInit) => {
    const req = input instanceof Request ? input : new Request(new URL(String(input), "http://localhost"), init);
    const url = new URL(req.url);
    const method = req.method.toUpperCase();
    let body: unknown = undefined;
    if (method !== "GET")
      body = await req
        .clone()
        .text()
        .then((t) => (t ? JSON.parse(t) : undefined));
    served.push({ method, path: url.pathname, body });
    if (url.pathname === "/auth/me") return json(me);
    const hit = fixtures.find(([m, re]) => m === method && re.test(url.pathname));
    if (!hit) {
      unhandled.push(`${method} ${url.pathname}`);
      return json({ type: "about:blank", title: "Not found", status: 404, code: "NOT_FOUND" }, 404);
    }
    return json(hit[2], hit[3] ?? 200);
  };
  setHandler(handler);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  const view = render(
    <QueryClientProvider client={client}>
      <ToastProvider>
        <AnalyticsProvider>
          <RouterProvider router={router} />
        </AnalyticsProvider>
      </ToastProvider>
    </QueryClientProvider>,
  );
  return { ...view, router, unhandled, served };
}

function json(body: unknown, status = 200): Response {
  return new Response(status === 204 ? null : JSON.stringify(body), {
    status,
    headers: { "content-type": status >= 400 ? "application/problem+json" : "application/json" },
  });
}
