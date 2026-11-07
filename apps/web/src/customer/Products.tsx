import { data, errorInfoFrom, type IntelSchemas } from "@aurora/api-client";
import {
  Card,
  ChartCard,
  DataTable,
  ErrorState,
  Field,
  formatMoney,
  Money,
  parseRupeesToMinor,
  StatusBadge,
  Tabs,
  useToast,
} from "@aurora/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useLocation } from "react-router-dom";
import { Loadable, PageTitle, useDocumentTitle } from "../lib/query";
import { api, useAnalytics } from "../lib/session";

type Product = IntelSchemas["schemas"]["Product"];
const DISCLAIMER_LOAN = "Aurora Bank is a simulated bank; figures are illustrative and not a loan offer.";

function useProducts() {
  return useQuery({ queryKey: ["products"], queryFn: async () => data(await api.intel.GET("/v1/products")) });
}

function ProductCard(props: { p: Product; children?: React.ReactNode }) {
  const { analytics } = useAnalytics();
  return (
    <article
      className="card"
      style={{ boxShadow: "none" }}
      onFocus={() => analytics.track("product_view", { product_id: props.p.id })}
    >
      <h3>{props.p.name}</h3>
      <p className="small">{props.p.description}</p>
      <div className="row small">
        <span className="badge neutral">Risk {props.p.risk_level}/5</span>
        <span className="badge info">{(props.p.rate_bps / 100).toFixed(2)}% p.a.</span>
        {props.p.tax_benefit && <span className="badge success">Tax benefit</span>}
        {props.p.lock_in_months > 0 && <span className="badge warning">{props.p.lock_in_months}-month lock-in</span>}
      </div>
      {props.children}
    </article>
  );
}

function LoanCalculator(props: { loans: Product[] }) {
  const qc = useQueryClient();
  const toast = useToast();
  const { analytics } = useAnalytics();
  const [productId, setProductId] = useState(props.loans[0]?.id ?? "");
  const product = props.loans.find((p) => p.id === productId) ?? props.loans[0];
  const [amountText, setAmountText] = useState("300000");
  const [months, setMonths] = useState(36);
  const amount = parseRupeesToMinor(amountText);
  useEffect(() => {
    if (product) setMonths((m) => Math.min(Math.max(m, product.min_tenure_months), product.max_tenure_months));
  }, [product]);
  const valid = Boolean(product && amount && amount >= product.min_amount_minor && amount <= product.max_amount_minor);
  const eligibility = useQuery({
    enabled: valid,
    queryKey: ["eligibility", product?.id, amount, months],
    queryFn: async () =>
      data(
        await api.intel.POST("/v1/loans/eligibility", {
          body: { product_id: product!.id, amount: { amount_minor: amount!, currency: "INR" }, tenure_months: months },
        }),
      ),
  });
  const apps = useQuery({
    queryKey: ["loan-apps"],
    queryFn: async () => data(await api.intel.GET("/v1/loans/applications")),
  });
  const apply = useMutation({
    mutationFn: async () =>
      data(
        await api.intel.POST("/v1/loans/applications", {
          body: { product_id: product!.id, amount: { amount_minor: amount!, currency: "INR" }, tenure_months: months },
        }),
      ),
    onSuccess: () => {
      toast("Application submitted. We'll be in touch.");
      analytics.track("click", { element_id: "loan-apply", product_id: product!.id });
      void qc.invalidateQueries({ queryKey: ["loan-apps"] });
    },
  });
  if (!product) return null;
  const e = eligibility.data;
  return (
    <div className="stack">
      <Card title="EMI calculator and eligibility">
        <div className="grid grid-3">
          <Field label="Loan">
            {({ id }) => (
              <select id={id} value={product.id} onChange={(ev) => setProductId(ev.target.value)}>
                {props.loans.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name} — {(p.rate_bps / 100).toFixed(2)}%
                  </option>
                ))}
              </select>
            )}
          </Field>
          <Field
            label="Amount (₹)"
            hint={`${formatMoney(product.min_amount_minor)} to ${formatMoney(product.max_amount_minor)}`}
            error={amountText && !valid ? "Enter an amount within the range shown" : undefined}
          >
            {({ id, describedBy, invalid }) => (
              <input
                id={id}
                inputMode="numeric"
                value={amountText}
                aria-invalid={invalid}
                aria-describedby={describedBy}
                onChange={(ev) => setAmountText(ev.target.value)}
              />
            )}
          </Field>
          <Field label={`Tenure: ${months} months`}>
            {({ id }) => (
              <input
                id={id}
                type="range"
                min={product.min_tenure_months}
                max={product.max_tenure_months}
                step={product.max_tenure_months > 120 ? 12 : 6}
                value={months}
                onChange={(ev) => setMonths(Number(ev.target.value))}
                aria-valuetext={`${months} months`}
              />
            )}
          </Field>
        </div>
        <div aria-live="polite">
          {eligibility.isError && <ErrorState {...errorInfoFrom(eligibility.error)} />}
          {e && (
            <div className="stack" style={{ marginTop: 16 }}>
              <div className="grid grid-4">
                <div className="stat">
                  <div className="label">Monthly EMI</div>
                  <div className="value" data-testid="emi">
                    <Money value={e.emi} />
                  </div>
                </div>
                <div className="stat">
                  <div className="label">Total interest</div>
                  <div className="value">
                    <Money value={e.total_interest} />
                  </div>
                </div>
                <div className="stat">
                  <div className="label">You could borrow up to</div>
                  <div className="value">
                    <Money value={e.max_eligible} />
                  </div>
                </div>
                <div className="stat">
                  <div className="label">EMIs as share of income</div>
                  <div className="value">{(e.foir_bps / 100).toFixed(1)}%</div>
                  <div className="small muted">limit {(e.foir_limit_bps / 100).toFixed(0)}%</div>
                </div>
              </div>
              <div className={`alert ${e.eligible ? "success" : "warning"}`}>
                <strong>
                  {e.eligible
                    ? "You look eligible for this loan."
                    : "This amount doesn't fit our lending rules right now."}
                </strong>
                {e.reasons.map((r) => (
                  <p key={r} style={{ margin: 0 }}>
                    {r}
                  </p>
                ))}
              </div>
              <div className="row">
                <button
                  type="button"
                  className="btn"
                  disabled={!e.eligible || apply.isPending}
                  onClick={() => apply.mutate()}
                >
                  Apply for {formatMoney(amount!)}
                </button>
              </div>
              {apply.isError && <ErrorState {...errorInfoFrom(apply.error)} />}
              <details>
                <summary>Repayment schedule ({e.schedule?.length ?? 0} months)</summary>
                <DataTable
                  caption="Amortisation schedule"
                  rows={e.schedule ?? []}
                  rowKey={(i) => String(i.month)}
                  pageSize={12}
                  columns={[
                    { key: "m", header: "Month", render: (i) => i.month, numeric: true },
                    { key: "emi", header: "EMI", numeric: true, render: (i) => formatMoney(i.emi_minor) },
                    { key: "p", header: "Principal", numeric: true, render: (i) => formatMoney(i.principal_minor) },
                    { key: "int", header: "Interest", numeric: true, render: (i) => formatMoney(i.interest_minor) },
                    { key: "bal", header: "Balance", numeric: true, render: (i) => formatMoney(i.balance_minor) },
                  ]}
                />
              </details>
            </div>
          )}
        </div>
        <p className="small muted">{DISCLAIMER_LOAN}</p>
      </Card>
      <Card title="Your applications">
        <Loadable query={apps} isEmpty={(d) => !d.items.length} empty={{ title: "No applications yet" }}>
          {(d) => (
            <DataTable
              caption="Loan applications"
              captionHidden
              rows={d.items}
              rowKey={(a) => a.id}
              columns={[
                { key: "p", header: "Product", render: (a) => a.product_id },
                { key: "amt", header: "Amount", numeric: true, render: (a) => <Money value={a.amount} /> },
                { key: "emi", header: "EMI", numeric: true, render: (a) => <Money value={a.emi} /> },
                { key: "s", header: "Status", render: (a) => <StatusBadge status={a.status} tone="info" /> },
              ]}
            />
          )}
        </Loadable>
      </Card>
    </div>
  );
}

function Investments(props: { products: Product[] }) {
  const qc = useQueryClient();
  const questions = useQuery({
    queryKey: ["risk-q"],
    queryFn: async () => data(await api.intel.GET("/v1/risk-profile/questionnaire")),
  });
  const profile = useQuery({
    queryKey: ["risk-profile"],
    queryFn: async () => data(await api.intel.GET("/v1/risk-profile")),
  });
  const recos = useQuery({
    queryKey: ["recos"],
    queryFn: async () => data(await api.intel.GET("/v1/recommendations")),
  });
  const [answers, setAnswers] = useState<Record<string, number>>({});
  const [retake, setRetake] = useState(false);
  const submit = useMutation({
    mutationFn: async () => data(await api.intel.POST("/v1/risk-profile", { body: { answers } })),
    onSuccess: (r) => {
      qc.setQueryData(["risk-profile"], r);
      setRetake(false);
      void qc.invalidateQueries({ queryKey: ["recos"] });
    },
  });
  const p = profile.data?.profile;
  const maxRisk = p?.max_product_risk ?? 1;
  const suitable = props.products.filter((x) => x.family === "INVESTMENT" && x.risk_level <= maxRisk);
  const suggested = new Set(
    (recos.data?.items ?? []).filter((r) => r.family === "INVESTMENT").map((r) => r.product_id),
  );
  return (
    <div className="stack">
      {(!p || retake) && (
        <Card title="Your risk profile">
          <Loadable query={questions}>
            {(q) => (
              <form
                className="stack"
                onSubmit={(e) => {
                  e.preventDefault();
                  submit.mutate();
                }}
              >
                {q.questions.map((qq) => (
                  <fieldset key={qq.id} className="field" style={{ border: "none", padding: 0 }}>
                    <legend style={{ fontWeight: 600 }}>{qq.text}</legend>
                    <div className="stack" style={{ gap: 4 }}>
                      {qq.options.map((o, i) => (
                        <label key={o} className="row">
                          <input
                            type="radio"
                            name={qq.id}
                            checked={answers[qq.id] === i}
                            onChange={() => setAnswers({ ...answers, [qq.id]: i })}
                            required
                          />
                          {o}
                        </label>
                      ))}
                    </div>
                  </fieldset>
                ))}
                <p className="small muted">{q.disclaimer}</p>
                <div>
                  <button
                    type="submit"
                    className="btn"
                    disabled={Object.keys(answers).length < q.questions.length || submit.isPending}
                  >
                    See my profile
                  </button>
                </div>
                {submit.isError && <ErrorState {...errorInfoFrom(submit.error)} />}
              </form>
            )}
          </Loadable>
        </Card>
      )}
      {p && !retake && profile.data && (
        <div className="grid grid-2">
          <Card
            title="Your risk profile"
            action={
              <button type="button" className="btn ghost small" onClick={() => setRetake(true)}>
                Retake
              </button>
            }
          >
            <p>
              <strong data-testid="risk-category">{(p.category ?? "").replace(/_/g, " ").toLowerCase()}</strong> (score{" "}
              {p.score} of 40). Products up to risk level {p.max_product_risk} suit you.
            </p>
            <p>
              You could invest about{" "}
              <strong>
                <Money value={profile.data.investable_surplus} />
              </strong>{" "}
              after keeping a 3-month emergency buffer.
            </p>
            <p className="small muted">{profile.data.disclaimer}</p>
          </Card>
          <ChartCard
            title="Suggested allocation for your profile"
            categories={profile.data.allocation.map((a) => a.asset_class)}
            series={[{ name: "Suggested share (%)", values: profile.data.allocation.map((a) => a.suggested_pct) }]}
            xLabel="Asset class"
            yLabel="Share of investable amount (%)"
            format={(v) => `${v}%`}
            height={220}
          />
        </div>
      )}
      <Card title="Investments that suit your profile">
        <div className="grid grid-3">
          {suitable.map((x) => (
            <ProductCard key={x.id} p={x}>
              {suggested.has(x.id) && <span className="badge success">Recommended for you</span>}
            </ProductCard>
          ))}
        </div>
        <p className="small muted">
          Educational information from a simulated bank, not investment advice. Past performance is not indicative of
          future returns.
        </p>
      </Card>
    </div>
  );
}

export default function Products() {
  useDocumentTitle("Products");
  const products = useProducts();
  const loc = useLocation();
  const [tab, setTab] = useState(loc.pathname.endsWith("/loans") ? "loans" : "loans");
  return (
    <div className="stack">
      <PageTitle title="Products" lead="Loans, investments, savings and insurance from Aurora Bank (simulated)." />
      <Loadable query={products}>
        {(d) => (
          <Tabs
            label="Product families"
            value={tab}
            onChange={setTab}
            tabs={[
              {
                id: "loans",
                label: "Loans",
                content: <LoanCalculator loans={d.items.filter((p) => p.family === "LOAN")} />,
              },
              { id: "investments", label: "Investments", content: <Investments products={d.items} /> },
              {
                id: "savings",
                label: "Savings",
                content: (
                  <div className="grid grid-3">
                    {d.items
                      .filter((p) => p.family === "SAVINGS")
                      .map((p) => (
                        <ProductCard key={p.id} p={p} />
                      ))}
                  </div>
                ),
              },
              {
                id: "insurance",
                label: "Insurance",
                content: (
                  <div className="grid grid-3">
                    {d.items
                      .filter((p) => p.family === "INSURANCE")
                      .map((p) => (
                        <ProductCard key={p.id} p={p} />
                      ))}
                  </div>
                ),
              },
            ]}
          />
        )}
      </Loadable>
    </div>
  );
}
