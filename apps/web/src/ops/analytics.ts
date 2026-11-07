import { data } from "@aurora/api-client";
import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/session";

/** Shapes of `/v1/analytics/{name}` (one path, several views — see docs/data/metrics.md). */
export interface Overview {
  dau: number;
  wau: number;
  mau: number;
  sessions_per_user_30d: number;
  avg_session_seconds_30d: number;
  transfer_funnel: { initiated: number; authorised: number; completed: number; dropped: number } | null;
  feature_adoption: { feature: string; users: number }[];
  as_of: string;
}
export interface EngagementDay {
  day: string;
  active_users: number;
  sessions: number;
  page_views: number;
}
export interface SpendView {
  spend_by_segment_category_month: {
    segment_code: string;
    category: string;
    month: string;
    spend_minor: number;
    customers: number;
  }[];
  income_vs_spend: { month: string; income_minor: number | null; spend_minor: number | null }[];
}
export interface Segment {
  code: string;
  name: string;
  description: string;
  size: number;
  model_version: string;
  computed_at: string;
}
export interface Affinity {
  segment_code: string;
  product_id: string;
  adoption_rate: number;
  lift: number | null;
}
export interface RecoPerf {
  daily: { day: string; impressions: number; clicks: number; dismissals: number; applications: number }[];
  by_product: {
    product_id: string;
    impressions: number;
    clicks: number;
    dismissals: number;
    applications: number;
    ctr: number | null;
    conversion: number | null;
  }[];
}

type Name = "overview" | "engagement" | "spend" | "segments" | "product-affinity" | "recommendations";

export function useAnalyticsView<T>(name: Name) {
  return useQuery({
    queryKey: ["analytics", name],
    queryFn: async () =>
      data(await api.intel.GET("/v1/analytics/{name}", { params: { path: { name } } })) as unknown as T,
  });
}

export function monthLabel(iso: string): string {
  return new Date(`${iso.slice(0, 7)}-01T00:00:00Z`).toLocaleString("en-IN", {
    month: "short",
    year: "2-digit",
    timeZone: "UTC",
  });
}
