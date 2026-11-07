import { Card, ChartCard, DataTable, formatPercent, StatTile } from "@aurora/ui";
import { Loadable, PageTitle, useDocumentTitle } from "../lib/query";
import { useAnalyticsView, type RecoPerf } from "./analytics";

const FAMILY: Record<string, string> = {
  LN: "Loans",
  FD: "Investments",
  RD: "Investments",
  MF: "Investments",
  GOV: "Investments",
  SV: "Savings",
  INS: "Insurance",
};

export default function RecoPerformance() {
  useDocumentTitle("Recommendation performance");
  const q = useAnalyticsView<RecoPerf>("recommendations");
  return (
    <div className="stack">
      <PageTitle
        title="Recommendation performance"
        lead="Impressions, clicks, dismissals and applications from recommendation feedback."
      />
      <Loadable query={q} isEmpty={(d) => !d.by_product.length} empty={{ title: "No recommendation feedback yet" }}>
        {(d) => {
          const t = d.by_product.reduce(
            (a, r) => ({
              imp: a.imp + r.impressions,
              clk: a.clk + r.clicks,
              dis: a.dis + r.dismissals,
              app: a.app + r.applications,
            }),
            { imp: 0, clk: 0, dis: 0, app: 0 },
          );
          const fam = new Map<string, { imp: number; clk: number; app: number }>();
          for (const r of d.by_product) {
            const f = FAMILY[r.product_id.split("-")[0] ?? ""] ?? "Other";
            const v = fam.get(f) ?? { imp: 0, clk: 0, app: 0 };
            v.imp += r.impressions;
            v.clk += r.clicks;
            v.app += r.applications;
            fam.set(f, v);
          }
          const days = d.daily.slice(0, 30).reverse();
          return (
            <>
              <div className="grid grid-4">
                <StatTile label="Impressions" value={t.imp} />
                <StatTile label="Click-through rate" value={t.imp ? formatPercent(t.clk / t.imp) : "—"} />
                <StatTile label="Dismiss rate" value={t.imp ? formatPercent(t.dis / t.imp) : "—"} />
                <StatTile label="Conversion (applied ÷ shown)" value={t.imp ? formatPercent(t.app / t.imp, 2) : "—"} />
              </div>
              <ChartCard
                title={`${[...fam.entries()].sort((a, b) => b[1].clk / Math.max(b[1].imp, 1) - a[1].clk / Math.max(a[1].imp, 1))[0]?.[0] ?? "—"} has the highest click-through`}
                subtitle="Click-through rate by product family"
                categories={[...fam.keys()]}
                series={[
                  {
                    name: "CTR (%)",
                    values: [...fam.values()].map((v) => Math.round((v.clk / Math.max(v.imp, 1)) * 1000) / 10),
                  },
                ]}
                xLabel="Family"
                yLabel="CTR (%)"
                format={(v) => `${v}%`}
                height={240}
              />
              <ChartCard
                title="Daily feedback"
                subtitle="Impressions, clicks and dismissals per IST day"
                categories={days.map((x) => x.day.slice(5))}
                series={[
                  { name: "Impressions", values: days.map((x) => x.impressions), type: "line" },
                  { name: "Clicks", values: days.map((x) => x.clicks), type: "line" },
                  { name: "Dismissals", values: days.map((x) => x.dismissals), type: "line" },
                ]}
                xLabel="Day"
                yLabel="Events"
              />
              <Card title="By product">
                <DataTable
                  caption="Recommendation performance by product"
                  captionHidden
                  rows={d.by_product}
                  rowKey={(r) => r.product_id}
                  columns={[
                    { key: "p", header: "Product", render: (r) => r.product_id },
                    {
                      key: "i",
                      header: "Impressions",
                      numeric: true,
                      render: (r) => r.impressions,
                      sortValue: (r) => r.impressions,
                    },
                    {
                      key: "c",
                      header: "CTR",
                      numeric: true,
                      render: (r) => (r.ctr === null ? "—" : formatPercent(r.ctr)),
                      sortValue: (r) => r.ctr ?? 0,
                    },
                    { key: "d", header: "Dismissed", numeric: true, render: (r) => r.dismissals },
                    { key: "a", header: "Applied", numeric: true, render: (r) => r.applications },
                    {
                      key: "v",
                      header: "Conversion",
                      numeric: true,
                      render: (r) => (r.conversion === null ? "—" : formatPercent(r.conversion, 2)),
                    },
                  ]}
                />
              </Card>
              <Card title="Offline evaluation">
                <p>
                  Holdout precision@3 0.1325 vs popularity baseline 0.1129; recall@5 0.38 vs 0.41; catalogue coverage
                  0.94 vs 0.39 (docs/testing/reco-eval.md, re-run with <code>make eval-reco</code>).
                </p>
              </Card>
            </>
          );
        }}
      </Loadable>
    </div>
  );
}
