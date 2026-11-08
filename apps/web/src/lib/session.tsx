import { ApiError, createApi, setCsrfRefresher, setCsrfToken, type Api } from "@aurora/api-client";
import { Analytics, bffTransport } from "@aurora/analytics-sdk";
import { QueryClient, useQuery } from "@tanstack/react-query";
import { createContext, useContext, useEffect, useMemo, useRef, type ReactNode } from "react";
import { useLocation } from "react-router-dom";

export const api: Api = createApi();

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      retry: (n, e) => !(e instanceof ApiError && e.status < 500) && n < 2,
      refetchOnWindowFocus: false,
    },
  },
});

export interface Me {
  username: string;
  display_name: string;
  roles: string[];
  csrf_token: string;
  customer_id: string | null;
}

export const STAFF_ROLES = ["FRAUD_ANALYST", "FRAUD_SUPERVISOR", "DATA_ANALYST", "COMPLIANCE_OFFICER"];

export function loginUrl(returnTo: string): string {
  return `/auth/login?return_to=${encodeURIComponent(returnTo)}`;
}

async function fetchMe(): Promise<Me | null> {
  const r = await fetch("/auth/me", { credentials: "same-origin" });
  if (r.status === 401) return null;
  if (!r.ok) throw new ApiError(r.status, "ME_FAILED", "Could not load your session", r.headers.get("x-trace-id"));
  const me = (await r.json()) as Me;
  setCsrfToken(me.csrf_token);
  return me;
}

// A refused write (stale CSRF token after signing in elsewhere) re-reads the session once.
setCsrfRefresher(async () => {
  const me = await fetchMe();
  queryClient.setQueryData(["me"], me);
  return me?.csrf_token ?? null;
});

export function useMe() {
  return useQuery({ queryKey: ["me"], queryFn: fetchMe, staleTime: 5 * 60_000 });
}

export async function logout(): Promise<void> {
  const me = queryClient.getQueryData<Me | null>(["me"]);
  await fetch("/auth/logout", {
    method: "POST",
    credentials: "same-origin",
    headers: me ? { "X-CSRF-Token": me.csrf_token } : {},
  });
  queryClient.clear();
  window.location.assign("/");
}

// ------------------------------------------------------------------ analytics (customer area)
interface AnalyticsCtx {
  analytics: Analytics;
  setConsent: (analytics: boolean) => void;
}
const Ctx = createContext<AnalyticsCtx | null>(null);
let analyticsConsent = false;

export function AnalyticsProvider(props: { children: ReactNode }) {
  const value = useMemo<AnalyticsCtx>(() => {
    const analytics = new Analytics({
      transport: bffTransport(() => queryClient.getQueryData<Me | null>(["me"])?.csrf_token ?? null),
      hasConsent: () => analyticsConsent,
    });
    return {
      analytics,
      setConsent: (v: boolean) => {
        analyticsConsent = v;
        if (!v) analytics.reset();
      },
    };
  }, []);
  useEffect(() => {
    const onHide = () => value.analytics.unload();
    window.addEventListener("pagehide", onHide);
    return () => window.removeEventListener("pagehide", onHide);
  }, [value]);
  return <Ctx.Provider value={value}>{props.children}</Ctx.Provider>;
}

export function useAnalytics(): AnalyticsCtx {
  const v = useContext(Ctx);
  if (!v) throw new Error("AnalyticsProvider missing");
  return v;
}

/** Auto page views for the customer area (staff pages are never tracked). */
export function usePageViews(): void {
  const { analytics } = useAnalytics();
  const loc = useLocation();
  const last = useRef("");
  useEffect(() => {
    if (loc.pathname.startsWith("/app") && loc.pathname !== last.current) {
      last.current = loc.pathname;
      analytics.page(loc.pathname);
    }
  }, [loc.pathname, analytics]);
}

export function errorInfo(e: unknown): { message: string; referenceId: string | null } {
  if (e instanceof ApiError) return { message: e.detail || "The request failed.", referenceId: e.referenceId };
  return { message: "Something unexpected happened. Please try again.", referenceId: null };
}
