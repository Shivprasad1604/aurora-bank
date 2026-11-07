import {
  Card,
  ChartCard,
  DataTable,
  ErrorState,
  formatMoney,
  formatMoneyShort,
  formatPercent,
  StatTile,
} from "@aurora/ui";
import { useMemo, useState } from "react";
import { Loadable, PageTitle, useDocumentTitle } from "../lib/query";
import { errorInfo } from "../lib/session";
import {
  monthLabel,
  useAnalyticsView,
  type Affinity,
  type EngagementDay,
  type Overview,
  type Segment,
  type SpendView,
} from "./analytics";

export default function BehaviourAnalytics() {
  useDocumentTitle("Behaviour analytics");
  const overview = useAnalyticsView<Overview>("overview");
  const engagement = useAnalyticsView<EngagementDay[]>("engagement");
  const spend = useAnalyticsView<SpendView>("spend");
  const segments = useAnalyticsView<Segment[]>("segments");
  const affinity = useAnalyticsView<Affinity[]>("product-affinity");
  const [segment, setSegment] = useState("");
  const o = overview.data;
  const funnel = o?.transfer_funnel;
  const adoption = o?.feature_adoption ?? [];

  const segStats = useMemo(() => {
    const rows = spend.data?.spend_by_segment_category_month ?? [];
    const months = new Set(rows.map((r) => r.month)).size || 1;
    const by = new Map<string, { total: number; cats: Map<string, number> }>();
    for (const r of rows) {
      const v = by.get(r.segment_code) ?? { total: 0, cats: new Map() };
      v.total += r.spend_minor;
      v.cats.set(r.category, (v.cats.get(r.category) ?? 0) + r.spend_minor);
      by.set(r.segment_code, v);
    }
    return { by, months };
  }, [spend.data]);

  const heat = useMemo(() => {
    const rows = (spend.data?.spend_by_segment_category_month ?? []).filter(
      (r) => !segment || r.segment_code === segment,
    );
    const months = [...new Set(rows.map((r) => r.month))].sort().slice(-6);
    const cats = [...new Set(rows.map((r) => r.category))].sort();
    const cell = (c: string, m: string) =>
      rows.filter((r) => r.category === c && r.month === m).reduce((s, r) => s + r.spend_minor, 0);
    return { months, cats, cell };
  }, [spend.data, segment]);

  const eng = (engagement.data ?? []).slice(0, 30).reverse();
  const ivs = (spend.data?.income_vs_spend ?? []).slice(-6);
  return (
    <div className="stack">
      <PageTitle
        title="Behaviour analytics"
        lead="Pseudonymous, consent-based usage and spending patterns. Definitions: docs/data/metrics.md."
      />
      {/* Tiles and charts render at full size straight away and fill in when data arrives,
          so nothing below them shifts (CLS). */}
      {overview.isError && <ErrorState {...errorInfo(overview.error)} onRetry={() => void overview.refetch()} />}
      <div className="grid grid-4" aria-busy={overview.isPending}>
        <StatTile label="Daily active users" value={o ? o.dau : "…"} />
        <StatTile label="Weekly active users" value={o ? o.wau : "…"} />
        <StatTile label="Monthly active users" value={o ? o.mau : "…"} />
        <StatTile
          label="Sessions per user (30 d)"
          value={o ? o.sessions_per_user_30d.toFixed(2) : "…"}
          hint={o ? `avg ${Math.round(o.avg_session_seconds_30d / 60)} min per session` : undefined}
        />
      </div>
      {(!o || funnel) && (
        <ChartCard
          title={
            funnel
              ? `${formatPercent(funnel.initiated ? funnel.completed / funnel.initiated : 0)} of transfers complete`
              : "Transfer funnel"
          }
          subtitle="Transfer funnel: initiated → authorised → completed; dropped = cancelled, blocked or reversed"
          categories={["Initiated", "Authorised", "Completed", "Dropped"]}
          series={[
            {
              name: "Transfers",
              values: funnel ? [funnel.initiated, funnel.authorised, funnel.completed, funnel.dropped] : [],
            },
          ]}
          xLabel="Stage"
          yLabel="Transfers"
          height={240}
        />
      )}
      <ChartCard
        title={adoption[0] ? `Most used feature: ${adoption[0].feature || "home"}` : "Feature adoption"}
        subtitle="Distinct users per feature, last 30 days"
        categories={adoption.map((f) => f.feature || "home")}
        series={[{ name: "Users", values: adoption.map((f) => f.users) }]}
        xLabel="Feature"
        yLabel="Users"
        height={240}
      />
      <ChartCard
        title={eng.length ? `${eng.at(-1)?.active_users ?? 0} active users on the latest day` : "Daily engagement"}
        subtitle="Active users and sessions per IST day"
        categories={eng.map((d) => d.day.slice(5))}
        series={[
          { name: "Active users", values: eng.map((d) => d.active_users), type: "line" },
          { name: "Sessions", values: eng.map((d) => d.sessions), type: "line" },
        ]}
        xLabel="Day"
        yLabel="Count"
      />
      <Card title="Segments">
        <Loadable query={segments} isEmpty={(d) => !d.length} empty={{ title: "Segmentation has not run yet" }}>
          {(d) => (
            <DataTable
              caption="Customer segments"
              captionHidden
              rows={d}
              rowKey={(s) => s.code}
              columns={[
                {
                  key: "n",
                  header: "Segment",
                  render: (s) => (
                    <>
                      <strong>{s.name}</strong>
                      <div className="small muted">{s.description}</div>
                    </>
                  ),
                },
                { key: "z", header: "Customers", numeric: true, render: (s) => s.size, sortValue: (s) => s.size },
                {
                  key: "avg",
                  header: "Avg monthly spend",
                  numeric: true,
                  render: (s) => {
                    const v = segStats.by.get(s.code);
                    return v ? formatMoney(Math.round(v.total / Math.max(s.size, 1) / segStats.months)) : "—";
                  },
                },
                {
                  key: "top",
                  header: "Top categories",
                  render: (s) =>
                    [...(segStats.by.get(s.code)?.cats.entries() ?? [])]
                      .sort((a, b) => b[1] - a[1])
                      .slice(0, 3)
                      .map(([c]) => c)
                      .join(", ") || "—",
                },
              ]}
            />
          )}
        </Loadable>
      </Card>
      <Card
        title="Spend heatmap: category × month"
        action={
          <label className="row small">
            Segment
            <select value={segment} onChange={(e) => setSegment(e.target.value)}>
              <option value="">All segments</option>
              {(segments.data ?? []).map((s) => (
                <option key={s.code} value={s.code}>
                  {s.name}
                </option>
              ))}
            </select>
          </label>
        }
      >
        <div className="table-wrap">
          <table className="data">
            <caption className="sr-only">Spend by category and month</caption>
            <thead>
              <tr>
                <th scope="col">Category</th>
                {heat.months.map((m) => (
                  <th scope="col" className="num" key={m}>
                    {monthLabel(m)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {heat.cats.map((c) => {
                const max = Math.max(1, ...heat.cats.flatMap((cc) => heat.months.map((m) => heat.cell(cc, m))));
                return (
                  <tr key={c}>
                    <th scope="row">{c}</th>
                    {heat.months.map((m) => {
                      const v = heat.cell(c, m);
                      const a = v / max;
                      return (
                        <td
                          key={m}
                          className="num"
                          // Capped at 60% teal so the default dark text keeps ≥ 4.5:1 contrast in
                          // every cell (WCAG 1.4.3); the table toggle gives exact values.
                          style={{ background: `rgb(15 92 99 / ${Math.round(a * 60)}%)` }}
                        >
                          {formatMoneyShort(v)}
                        </td>
                      );
                    })}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Card>
      <ChartCard
        title={`Customers saved in ${ivs.filter((r) => (r.income_minor ?? 0) > (r.spend_minor ?? 0)).length} of the last ${ivs.length} months`}
        subtitle="Total income vs spend across customers"
        categories={ivs.map((r) => monthLabel(r.month))}
        series={[
          { name: "Income", values: ivs.map((r) => r.income_minor ?? 0) },
          { name: "Spend", values: ivs.map((r) => r.spend_minor ?? 0) },
        ]}
        xLabel="Month"
        yLabel="Amount (₹)"
        format={formatMoneyShort}
      />
      <Card title="Product affinity (lift by segment)">
        <Loadable query={affinity} isEmpty={(d) => !d.length} empty={{ title: "No holdings data yet" }}>
          {(d) => (
            <DataTable
              caption="Product affinity"
              captionHidden
              rows={d}
              rowKey={(a) => `${a.segment_code}-${a.product_id}`}
              pageSize={12}
              columns={[
                {
                  key: "s",
                  header: "Segment",
                  render: (a) => (segments.data ?? []).find((s) => s.code === a.segment_code)?.name ?? a.segment_code,
                },
                { key: "p", header: "Product", render: (a) => a.product_id },
                {
                  key: "r",
                  header: "Adoption",
                  numeric: true,
                  render: (a) => formatPercent(a.adoption_rate),
                  sortValue: (a) => a.adoption_rate,
                },
                {
                  key: "l",
                  header: "Lift",
                  numeric: true,
                  render: (a) => (a.lift === null ? "—" : `${a.lift.toFixed(2)}×`),
                  sortValue: (a) => a.lift ?? 0,
                },
              ]}
            />
          )}
        </Loadable>
      </Card>
    </div>
  );
}
