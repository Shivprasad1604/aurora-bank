import { data, type PaymentsSchemas } from "@aurora/api-client";
import {
  Card,
  DataTable,
  DateRangePicker,
  Drawer,
  EmptyState,
  ErrorState,
  Field,
  FilterBar,
  formatDateTime,
  formatDate,
  Money,
  parseRupeesToMinor,
} from "@aurora/ui";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Loadable, PageTitle, useDocumentTitle } from "../lib/query";
import { errorInfo } from "../lib/session";
import { api } from "../lib/session";

type Txn = PaymentsSchemas["schemas"]["Transaction"];
const CATEGORIES = [
  "Groceries",
  "Dining",
  "Shopping",
  "Travel",
  "Fuel",
  "Utilities",
  "Rent",
  "EMI",
  "Insurance",
  "Investments",
  "Entertainment",
  "Health",
  "Education",
  "Transfers",
  "Salary",
  "Interest",
  "Refunds",
  "Cash",
  "Other",
];

export default function Transactions() {
  useDocumentTitle("Transactions");
  const accounts = useQuery({
    queryKey: ["accounts"],
    queryFn: async () => data(await api.payments.GET("/v1/accounts")),
  });
  const [accountId, setAccountId] = useState<string>("");
  const [range, setRange] = useState({ from: "", to: "" });
  const [text, setText] = useState("");
  const [category, setCategory] = useState("");
  const [direction, setDirection] = useState<"" | "DR" | "CR">("");
  const [minAmount, setMinAmount] = useState("");
  const [selected, setSelected] = useState<Txn | null>(null);
  const account = accountId || accounts.data?.items[0]?.id || "";
  const minMinor = minAmount ? parseRupeesToMinor(minAmount) : null;
  const query = {
    limit: 200,
    ...(range.from ? { from: range.from } : {}),
    ...(range.to ? { to: range.to } : {}),
    ...(text ? { q: text } : {}),
    ...(category ? { category } : {}),
    ...(direction ? { direction } : {}),
    ...(minMinor !== null ? { min_amount_minor: minMinor } : {}),
  };
  const txns = useQuery({
    enabled: Boolean(account),
    queryKey: ["txns", account, query],
    queryFn: async () =>
      data(
        await api.payments.GET("/v1/accounts/{account_id}/transactions", {
          params: { path: { account_id: account }, query },
        }),
      ),
  });
  const csvHref = (() => {
    const p = new URLSearchParams(
      Object.entries(query)
        .filter(([k]) => k !== "limit")
        .map(([k, v]) => [k, String(v)]),
    );
    return `/api/accounts/${account}/transactions/export.csv?${p.toString()}`;
  })();
  return (
    <div className="stack">
      <PageTitle
        title="Transactions"
        lead="Search, filter and export your account history."
        action={
          account ? (
            <a className="btn secondary" href={csvHref} download>
              Export CSV
            </a>
          ) : null
        }
      />
      <Card>
        <FilterBar label="Transaction filters">
          <Field label="Account">
            {({ id }) => (
              <select id={id} value={account} onChange={(e) => setAccountId(e.target.value)}>
                {accounts.data?.items.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.nickname ?? a.type.toLowerCase()} ••{a.last4}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <DateRangePicker from={range.from} to={range.to} onChange={setRange} />
          <Field label="Search">
            {({ id }) => (
              <input
                id={id}
                type="search"
                value={text}
                maxLength={64}
                onChange={(e) => setText(e.target.value)}
                placeholder="Merchant or reference"
              />
            )}
          </Field>
          <Field label="Category">
            {({ id }) => (
              <select id={id} value={category} onChange={(e) => setCategory(e.target.value)}>
                <option value="">All</option>
                {CATEGORIES.map((c) => (
                  <option key={c}>{c}</option>
                ))}
              </select>
            )}
          </Field>
          <Field label="Type">
            {({ id }) => (
              <select id={id} value={direction} onChange={(e) => setDirection(e.target.value as "" | "DR" | "CR")}>
                <option value="">Money in and out</option>
                <option value="DR">Money out</option>
                <option value="CR">Money in</option>
              </select>
            )}
          </Field>
          <Field
            label="Minimum amount (₹)"
            error={minAmount && minMinor === null ? "Enter an amount like 1500 or 1500.50" : undefined}
          >
            {({ id, describedBy, invalid }) => (
              <input
                id={id}
                inputMode="decimal"
                value={minAmount}
                aria-invalid={invalid}
                aria-describedby={describedBy}
                onChange={(e) => setMinAmount(e.target.value)}
              />
            )}
          </Field>
        </FilterBar>
        {/* Transactions wait for an account: surface an accounts failure instead of loading forever. */}
        {accounts.isError ? (
          <ErrorState {...errorInfo(accounts.error)} onRetry={() => void accounts.refetch()} />
        ) : accounts.data && !accounts.data.items.length ? (
          <EmptyState title="No accounts yet" />
        ) : (
          <Loadable
            query={txns}
            isEmpty={(d) => !d.items.length}
            empty={{ title: "No transactions match", body: "Try widening the dates or clearing filters." }}
          >
            {(d) => (
              <DataTable
                caption={`${d.items.length} transactions`}
                rows={d.items}
                rowKey={(t) => t.id}
                pageSize={15}
                onRowClick={setSelected}
                columns={[
                  {
                    key: "date",
                    header: "Date",
                    render: (t) => formatDate(t.posted_at),
                    sortValue: (t) => t.posted_at,
                  },
                  { key: "desc", header: "Description", render: (t) => t.description },
                  { key: "cat", header: "Category", render: (t) => t.category, sortValue: (t) => t.category },
                  {
                    key: "amt",
                    header: "Amount",
                    numeric: true,
                    render: (t) => <Money value={t.amount} direction={t.direction as "DR" | "CR"} />,
                    sortValue: (t) => (t.direction === "DR" ? -1 : 1) * t.amount.amount_minor,
                  },
                  {
                    key: "bal",
                    header: "Balance",
                    numeric: true,
                    render: (t) => (t.balance_after ? <Money value={t.balance_after} /> : "—"),
                  },
                ]}
              />
            )}
          </Loadable>
        )}
      </Card>
      <Drawer open={selected !== null} title="Transaction details" onClose={() => setSelected(null)}>
        {selected && (
          <dl className="stack">
            <div>
              <dt className="small muted">Description</dt>
              <dd>{selected.description}</dd>
            </div>
            <div>
              <dt className="small muted">Amount</dt>
              <dd>
                <Money value={selected.amount} direction={selected.direction as "DR" | "CR"} />
              </dd>
            </div>
            <div>
              <dt className="small muted">When</dt>
              <dd>{formatDateTime(selected.posted_at)}</dd>
            </div>
            <div>
              <dt className="small muted">Category</dt>
              <dd>{selected.category}</dd>
            </div>
            <div>
              <dt className="small muted">Channel</dt>
              <dd>{selected.channel}</dd>
            </div>
            {selected.balance_after && (
              <div>
                <dt className="small muted">Balance after</dt>
                <dd>
                  <Money value={selected.balance_after} />
                </dd>
              </div>
            )}
            <div>
              <dt className="small muted">Reference id</dt>
              <dd>
                <code>{selected.id}</code>
              </dd>
            </div>
          </dl>
        )}
      </Drawer>
    </div>
  );
}
