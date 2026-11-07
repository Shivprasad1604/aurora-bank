import { data } from "@aurora/api-client";
import { Card, ChartCard, DataTable, formatMoney, formatPercent, StatTile, StatusBadge } from "@aurora/ui";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { Loadable, PageTitle, useDocumentTitle } from "../lib/query";
import { api } from "../lib/session";

function psiState(v: number | null | undefined): { tone: "success" | "warning" | "danger"; label: string } {
  if (v === null || v === undefined) return { tone: "success", label: "no data" };
  if (v >= 0.25) return { tone: "danger", label: `PSI ${v.toFixed(2)} — drift` };
  if (v >= 0.1) return { tone: "warning", label: `PSI ${v.toFixed(2)} — watch` };
  return { tone: "success", label: `PSI ${v.toFixed(2)} — stable` };
}

export default function FraudMonitoring() {
  useDocumentTitle("Fraud monitoring");
  const overview = useQuery({
    queryKey: ["fraud-overview"],
    queryFn: async () => data(await api.payments.GET("/v1/ops/fraud/overview")),
    refetchInterval: 30_000,
  });
  const queue = useQuery({
    queryKey: ["queue", "all"],
    queryFn: async () =>
      data(await api.payments.GET("/v1/ops/alerts", { params: { query: { include_closed: true } } })),
  });
  const models = useQuery({ queryKey: ["models"], queryFn: async () => data(await api.risk.GET("/v1/models")) });
  const drift = useQuery({ queryKey: ["drift"], queryFn: async () => data(await api.risk.GET("/v1/drift/latest")) });
  const rules = useQuery({ queryKey: ["rules"], queryFn: async () => data(await api.risk.GET("/v1/rules")) });

  const items = queue.data?.items ?? [];
  const byDay = new Map<string, Record<string, number>>();
  const reasons = new Map<string, number>();
  for (const a of items) {
    const d = a.created_at.slice(0, 10);
    const row = byDay.get(d) ?? {};
    row[a.priority] = (row[a.priority] ?? 0) + 1;
    byDay.set(d, row);
    for (const r of a.reasons) reasons.set(r, (reasons.get(r) ?? 0) + 1);
  }
  const days = [...byDay.keys()].sort().slice(-14);
  const topReasons = [...reasons.entries()].sort((a, b) => b[1] - a[1]).slice(0, 8);
  const highRisk = new Map<string, { name: string; count: number; amount: number }>();
  for (const a of items) {
    const k = a.customer_masked ?? "—";
    const v = highRisk.get(k) ?? { name: k, count: 0, amount: 0 };
    v.count += 1;
    v.amount += a.amount.amount_minor;
    highRisk.set(k, v);
  }
  const rep = models.data?.report;
  const champion = models.data?.loaded.champion ?? "—";
  const challenger = models.data?.loaded.challenger ?? "none";
  const report = drift.data?.report;
  const score = psiState(report?.score_psi ?? null);
  return (
    <div className="stack">
      <PageTitle title="Fraud monitoring" lead="Live view of alerts, losses prevented and model health." />
      <Loadable query={overview} lines={2}>
        {(o) => (
          <div className="grid grid-4">
            <StatTile label="Open alerts — critical" value={o.open_alerts_by_priority["CRITICAL"] ?? 0} />
            <StatTile label="Open alerts — high" value={o.open_alerts_by_priority["HIGH"] ?? 0} />
            <StatTile label="Open alerts — medium" value={o.open_alerts_by_priority["MEDIUM"] ?? 0} />
            <StatTile
              label="SLA breaches (open)"
              value={o.sla_breaches_open}
              hint={o.sla_breaches_open ? "Needs supervisor attention" : "None"}
            />
            <StatTile label="Value held" value={formatMoney(o.value_held_minor)} />
            <StatTile label="Value prevented" value={formatMoney(o.value_prevented_minor)} />
            <StatTile
              label="False-positive rate"
              value={
                o.false_positive_rate === null || o.false_positive_rate === undefined
                  ? "—"
                  : formatPercent(o.false_positive_rate)
              }
              hint={`${o.cases_closed} cases closed`}
            />
            <StatTile
              label="Mean time to resolve"
              value={o.mean_time_to_resolve_seconds ? `${(o.mean_time_to_resolve_seconds / 3600).toFixed(1)} h` : "—"}
            />
            <StatTile
              label="Fail-safe decisions"
              value={o.failsafe_decisions}
              hint="Risk engine unavailable at decision time"
            />
          </div>
        )}
      </Loadable>
      <div className="grid grid-2">
        <ChartCard
          title={`${items.length} alerts in the window; ${items.filter((a) => a.priority === "CRITICAL").length} critical`}
          subtitle="Alerts per day by priority"
          categories={days}
          series={["CRITICAL", "HIGH", "MEDIUM"].map((p) => ({
            name: p.toLowerCase(),
            values: days.map((d) => byDay.get(d)?.[p] ?? 0),
            stack: "a",
          }))}
          xLabel="Day (UTC)"
          yLabel="Alerts"
        />
        <ChartCard
          title={topReasons[0] ? `Most common reason: ${topReasons[0][0]}` : "Top reason codes"}
          subtitle="Reasons across alerts"
          categories={topReasons.map(([r]) => (r.length > 38 ? `${r.slice(0, 36)}…` : r))}
          series={[{ name: "Alerts", values: topReasons.map(([, n]) => n) }]}
          xLabel="Alerts"
          yLabel="Reason"
          horizontal
          height={320}
        />
      </div>
      <Card title="Model health">
        <div className="grid grid-4">
          <StatTile label="Champion" value={champion} />
          <StatTile
            label="Challenger (shadow)"
            value={challenger}
            hint={rep ? `${rep.shadow_scores} shadow scores` : undefined}
          />
          <StatTile label="Champion PR-AUC (shadow traffic)" value={rep?.champion_pr_auc?.toFixed(3) ?? "—"} />
          <StatTile
            label="Scoring latency p99"
            value={rep?.latency_ms_p99 !== undefined ? `${rep.latency_ms_p99} ms` : "—"}
          />
        </div>
        <div className="row" style={{ marginTop: 12 }}>
          <span>Score drift:</span> <StatusBadge status="drift" tone={score.tone} label={score.label} />
          {report?.alert_rate_by_band &&
            Object.entries(report.alert_rate_by_band).map(([band, rate]) => (
              <span key={band} className="badge neutral">
                {band}: {formatPercent(rate)}
              </span>
            ))}
        </div>
        {report?.feature_psi && (
          <details>
            <summary>Feature drift ({Object.keys(report.feature_psi).length} features)</summary>
            <ul className="row" style={{ listStyle: "none", padding: 0 }}>
              {Object.entries(report.feature_psi)
                .sort((a, b) => b[1] - a[1])
                .slice(0, 12)
                .map(([f, v]) => {
                  const s = psiState(v);
                  return (
                    <li key={f}>
                      <StatusBadge status={f} tone={s.tone} label={`${f}: ${v.toFixed(2)}`} />
                    </li>
                  );
                })}
            </ul>
          </details>
        )}
        <p className="small muted">PSI under 0.10 is stable, 0.10–0.25 needs watching, above 0.25 indicates drift.</p>
      </Card>
      <div className="grid grid-2">
        <Card title="Rules">
          <Loadable query={rules}>
            {(r) => (
              <DataTable
                caption="Active rules"
                captionHidden
                rows={r.items.filter((x) => x.status === "ACTIVE")}
                rowKey={(x) => x.id}
                columns={[
                  { key: "k", header: "Rule", render: (x) => `${x.rule_key} ${x.name}` },
                  { key: "w", header: "Weight", numeric: true, render: (x) => x.score_weight ?? 0 },
                  { key: "f", header: "Floor", render: (x) => x.floor_band ?? "—" },
                ]}
              />
            )}
          </Loadable>
        </Card>
        <Card title="Customers with most alerts" action={<Link to="/ops/alerts">Open queue</Link>}>
          <DataTable
            caption="High-risk customers (masked)"
            captionHidden
            rows={[...highRisk.values()].sort((a, b) => b.count - a.count).slice(0, 10)}
            rowKey={(x) => x.name}
            columns={[
              { key: "n", header: "Customer", render: (x) => x.name },
              { key: "c", header: "Alerts", numeric: true, render: (x) => x.count },
              { key: "a", header: "Value", numeric: true, render: (x) => formatMoney(x.amount) },
            ]}
          />
        </Card>
      </div>
    </div>
  );
}
