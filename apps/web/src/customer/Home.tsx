import { data } from "@aurora/api-client";
import {
  Card,
  ChartCard,
  DataTable,
  formatDate,
  formatMoney,
  formatMoneyShort,
  Money,
  StatusBadge,
  useToast,
} from "@aurora/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo } from "react";
import { Link } from "react-router-dom";
import { Loadable, PageTitle, useDocumentTitle } from "../lib/query";
import { api, useAnalytics, useMe } from "../lib/session";

function useAccounts() {
  return useQuery({ queryKey: ["accounts"], queryFn: async () => data(await api.payments.GET("/v1/accounts")) });
}

function monthLabel(iso: string): string {
  return new Date(`${iso.slice(0, 7)}-01T00:00:00Z`).toLocaleString("en-IN", {
    month: "short",
    year: "2-digit",
    timeZone: "UTC",
  });
}

function Attention() {
  const alerts = useQuery({ queryKey: ["alerts"], queryFn: async () => data(await api.payments.GET("/v1/alerts")) });
  const transfers = useQuery({
    queryKey: ["transfers"],
    queryFn: async () => data(await api.payments.GET("/v1/transfers", { params: { query: { limit: 20 } } })),
  });
  const open = (alerts.data?.items ?? []).filter((a) => a.customer_response === "NONE" && a.status !== "RESOLVED");
  const held = (transfers.data?.items ?? []).filter((t) => t.status === "HELD");
  if (!open.length && !held.length) return null;
  return (
    <section className="alert warning" aria-label="Needs your attention">
      <h2>Needs your attention</h2>
      <ul>
        {open.map((a) => (
          <li key={a.id}>
            Was this you? A payment of <Money value={a.amount} /> needs your answer —{" "}
            <Link to="/app/security">review it in the Security centre</Link>.
          </li>
        ))}
        {held.map((t) => (
          <li key={t.id}>
            Your transfer of <Money value={t.amount} /> is on hold while we check it for your safety.
          </li>
        ))}
      </ul>
    </section>
  );
}

function Recommendations() {
  const qc = useQueryClient();
  const toast = useToast();
  const { analytics } = useAnalytics();
  const q = useQuery({ queryKey: ["recos"], queryFn: async () => data(await api.intel.GET("/v1/recommendations")) });
  const dismiss = useMutation({
    mutationFn: async (id: string) =>
      api.intel.POST("/v1/recommendations/{rec_id}/feedback", {
        params: { path: { rec_id: id } },
        body: { type: "DISMISS" },
      }),
    onSuccess: () => {
      toast("Recommendation dismissed — we won't show it for 30 days.");
      void qc.invalidateQueries({ queryKey: ["recos"] });
    },
  });
  const items = (q.data?.items ?? []).slice(0, 3);
  useEffect(() => {
    items.forEach((r, i) => {
      if (r.id) {
        analytics.track("reco_impression", {
          recommendation_id: r.id,
          product_id: r.product_id,
          properties: { position: i + 1 },
        });
        void api.intel.POST("/v1/recommendations/{rec_id}/feedback", {
          params: { path: { rec_id: r.id } },
          body: { type: "IMPRESSION" },
        });
      }
    });
    // impressions once per load of this list
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q.data]);
  return (
    <Card title="Recommended for you" action={<Link to="/app/products">All products</Link>}>
      <Loadable query={q} isEmpty={(d) => !d.items.length} empty={{ title: "No recommendations yet" }}>
        {(d) => (
          <div className="grid grid-3">
            {items.map((r) => (
              <article key={r.product_id} className="card" style={{ boxShadow: "none" }}>
                <h3>{r.name}</h3>
                {!d.personalised && <span className="badge neutral">Not personalised</span>}
                <ul className="small">
                  {r.reasons.map((x) => (
                    <li key={x}>{x}</li>
                  ))}
                </ul>
                <div className="row">
                  <Link
                    className="btn secondary small"
                    to={r.family === "LOAN" ? "/app/products/loans" : "/app/products"}
                    onClick={() => {
                      analytics.track("reco_click", { recommendation_id: r.id ?? undefined, product_id: r.product_id });
                      if (r.id)
                        void api.intel.POST("/v1/recommendations/{rec_id}/feedback", {
                          params: { path: { rec_id: r.id } },
                          body: { type: "CLICK" },
                        });
                    }}
                  >
                    Learn more<span className="sr-only"> about {r.name}</span>
                  </Link>
                  {r.id && (
                    <button
                      type="button"
                      className="btn ghost small"
                      onClick={() => {
                        analytics.track("reco_dismiss", {
                          recommendation_id: r.id ?? undefined,
                          product_id: r.product_id,
                        });
                        dismiss.mutate(r.id!);
                      }}
                    >
                      Dismiss<span className="sr-only"> {r.name}</span>
                    </button>
                  )}
                </div>
              </article>
            ))}
          </div>
        )}
      </Loadable>
    </Card>
  );
}

function Insights() {
  const summary = useQuery({
    queryKey: ["insights"],
    queryFn: async () => data(await api.intel.GET("/v1/insights/summary")),
  });
  const spending = useQuery({
    queryKey: ["spending"],
    queryFn: async () => data(await api.intel.GET("/v1/insights/spending")),
  });
  const months = useMemo(
    () => [...new Set((spending.data?.by_category_month ?? []).map((r) => r.month))].sort(),
    [spending.data],
  );
  const thisM = months.at(-1);
  const lastM = months.at(-2);
  const cats = useMemo(() => {
    const totals = new Map<string, [number, number]>();
    for (const r of spending.data?.by_category_month ?? []) {
      const t = totals.get(r.category) ?? [0, 0];
      if (r.month === lastM) t[0] += r.amount.amount_minor;
      if (r.month === thisM) t[1] += r.amount.amount_minor;
      totals.set(r.category, t);
    }
    return [...totals.entries()].sort((a, b) => b[1][1] + b[1][0] - (a[1][1] + a[1][0])).slice(0, 8);
  }, [spending.data, thisM, lastM]);
  const ivs = (spending.data?.income_vs_spend ?? []).slice(-6);
  const thisTotal = cats.reduce((s, [, v]) => s + v[1], 0);
  const lastTotal = cats.reduce((s, [, v]) => s + v[0], 0);
  return (
    <>
      <div className="grid grid-2">
        <Loadable query={spending} lines={6}>
          {() => (
            <ChartCard
              title={
                lastM && thisM
                  ? `Spending ${thisTotal <= lastTotal ? "is lower" : "is higher"} this month: ${formatMoney(thisTotal)} vs ${formatMoney(lastTotal)}`
                  : "Spending by category"
              }
              subtitle="This month vs last month, top categories"
              categories={cats.map(([c]) => c)}
              series={[
                { name: lastM ? monthLabel(lastM) : "Last month", values: cats.map(([, v]) => v[0]) },
                { name: thisM ? monthLabel(thisM) : "This month", values: cats.map(([, v]) => v[1]) },
              ]}
              xLabel="Category"
              yLabel="Spend (₹)"
              format={formatMoneyShort}
            />
          )}
        </Loadable>
        <Loadable query={spending} lines={6}>
          {() => (
            <ChartCard
              title={`You saved in ${ivs.filter((r) => r.income.amount_minor > r.spend.amount_minor).length} of the last ${ivs.length} months`}
              subtitle="Income vs spend, last 6 months"
              categories={ivs.map((r) => monthLabel(r.month))}
              series={[
                { name: "Income", values: ivs.map((r) => r.income.amount_minor), type: "line" },
                { name: "Spend", values: ivs.map((r) => r.spend.amount_minor), type: "line" },
              ]}
              xLabel="Month"
              yLabel="Amount (₹)"
              format={formatMoneyShort}
            />
          )}
        </Loadable>
      </div>
      <Card title="Financial health">
        <Loadable query={summary}>
          {(s) => (
            <div className="grid grid-4">
              <div>
                <div className="stat">
                  <div className="label">Health score</div>
                  <div className="value" aria-describedby="health-scale">
                    {s.health_score}
                    <span className="small muted"> / 100</span>
                  </div>
                </div>
                <div className="progress" role="img" aria-label={`Health score ${s.health_score} out of 100`}>
                  <span style={{ width: `${s.health_score}%` }} />
                </div>
                <p id="health-scale" className="small muted">
                  Based on saving rate, spending stability and emergency buffer.
                </p>
              </div>
              {Object.entries(s.health_factors).map(([k, f]) => (
                <div key={k}>
                  <div className="small muted">{k.replace(/_/g, " ")}</div>
                  <div>
                    <strong>{f.points}</strong> points
                  </div>
                  <div className="small">{f.tip}</div>
                </div>
              ))}
            </div>
          )}
        </Loadable>
      </Card>
    </>
  );
}

export default function Home() {
  useDocumentTitle("Home");
  const me = useMe();
  const accounts = useAccounts();
  const first = accounts.data?.items[0];
  const txns = useQuery({
    enabled: Boolean(first),
    queryKey: ["txns", first?.id, "recent"],
    queryFn: async () =>
      data(
        await api.payments.GET("/v1/accounts/{account_id}/transactions", {
          params: { path: { account_id: first!.id }, query: { limit: 6 } },
        }),
      ),
  });
  return (
    <div className="stack">
      <PageTitle
        title={`Hello, ${me.data?.display_name.split(" ")[0] ?? ""}`}
        lead="Here's where your money stands today."
        action={
          <div className="row">
            <Link className="btn" to="/app/transfer">
              Make a transfer
            </Link>
            <Link className="btn secondary" to="/app/payees">
              Add payee
            </Link>
          </div>
        }
      />
      <Attention />
      <Loadable query={accounts} isEmpty={(d) => !d.items.length} empty={{ title: "No accounts yet" }}>
        {(d) => (
          <div className="grid grid-3">
            <div className="card stat hero">
              <div className="label">Total available balance</div>
              <div className="value" data-testid="total-balance">
                <Money value={d.items.reduce((s, a) => s + a.available_balance.amount_minor, 0)} />
              </div>
            </div>
            {d.items.map((a) => (
              <div key={a.id} className="card stat account-card">
                <div className="label">
                  {a.nickname ?? a.type.toLowerCase()} ••{a.last4} <StatusBadge status={a.status} />
                </div>
                <div className="value">
                  <Money value={a.available_balance} />
                </div>
                <div className="small muted">
                  Ledger <Money value={a.ledger_balance} />
                </div>
              </div>
            ))}
          </div>
        )}
      </Loadable>
      <Card title="Recent transactions" action={<Link to="/app/transactions">See all</Link>}>
        <Loadable query={txns} isEmpty={(d) => !d.items.length} empty={{ title: "No transactions yet" }}>
          {(d) => (
            <DataTable
              caption="Six most recent transactions"
              captionHidden
              rows={d.items}
              rowKey={(t) => t.id}
              columns={[
                { key: "date", header: "Date", render: (t) => formatDate(t.posted_at) },
                { key: "desc", header: "Description", render: (t) => t.description },
                { key: "cat", header: "Category", render: (t) => t.category },
                {
                  key: "amt",
                  header: "Amount",
                  numeric: true,
                  render: (t) => <Money value={t.amount} direction={t.direction as "DR" | "CR"} />,
                },
              ]}
            />
          )}
        </Loadable>
      </Card>
      <Insights />
      <Recommendations />
    </div>
  );
}
