import { data, errorInfoFrom, idempotencyKey, type PaymentsSchemas } from "@aurora/api-client";
import {
  Card,
  DataTable,
  ErrorState,
  Field,
  formatDate,
  formatDateTime,
  formatMoney,
  Money,
  OtpInput,
  parseRupeesToMinor,
  StatusBadge,
  Stepper,
  Timeline,
  useToast,
} from "@aurora/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Loadable, PageTitle, useDocumentTitle } from "../lib/query";
import { api, useAnalytics } from "../lib/session";

type Transfer = PaymentsSchemas["schemas"]["Transfer"];
const TERMINAL = new Set(["COMPLETED", "CANCELLED", "BLOCKED", "REVERSED"]);
const STATUS_TEXT: Record<string, string> = {
  AWAITING_AUTH: "Waiting for your one-time password",
  AUTHORISED: "Authorised",
  FUNDS_RESERVED: "Funds reserved",
  SENT_TO_NETWORK: "Sent to the receiving bank",
  POSTED: "Posted",
  COMPLETED: "Completed",
  HELD: "On hold for a safety check",
  BLOCKED: "Blocked for your protection",
  REVERSED: "Returned by the receiving bank — your money is back",
  CANCELLED: "Cancelled",
};

/** Live status via SSE (`/api/transfers/{id}/events`, cookie-authenticated, same origin). */
function useLiveStatus(id: string | null, initial: string | undefined) {
  const [status, setStatus] = useState(initial);
  const qc = useQueryClient();
  useEffect(() => setStatus(initial), [initial]);
  useEffect(() => {
    if (!id || (initial && TERMINAL.has(initial))) return;
    const es = new EventSource(`/api/transfers/${id}/events`);
    es.addEventListener("status", (e) => {
      const s = (JSON.parse((e as MessageEvent<string>).data) as { status: string }).status;
      setStatus(s);
      if (TERMINAL.has(s)) {
        es.close();
        void qc.invalidateQueries({ queryKey: ["transfers"] });
        void qc.invalidateQueries({ queryKey: ["accounts"] });
      }
    });
    es.onerror = () => es.close();
    // Fallback: some proxies (for example a free Cloudflare quick tunnel) buffer event streams, so
    // the status would arrive late. Polling the transfer every 3 s keeps the page correct anyway.
    const poll = window.setInterval(() => {
      void (async () => {
        const res = await api.payments.GET("/v1/transfers/{transfer_id}", { params: { path: { transfer_id: id } } });
        const s = res.data?.status;
        if (!s) return;
        setStatus(s);
        if (TERMINAL.has(s)) {
          window.clearInterval(poll);
          es.close();
          void qc.invalidateQueries({ queryKey: ["transfers"] });
          void qc.invalidateQueries({ queryKey: ["accounts"] });
        }
      })();
    }, 3000);
    return () => {
      window.clearInterval(poll);
      es.close();
    };
  }, [id, initial, qc]);
  return status;
}

function Questionnaire(props: { transfer: Transfer; onDone: (t: Transfer) => void }) {
  const [a, setA] = useState({ asked_to_move_money: false, contacted_unexpectedly: false, promised_returns: false });
  const submit = useMutation({
    mutationFn: async () =>
      data(
        await api.payments.POST("/v1/transfers/{transfer_id}/questionnaire", {
          params: { path: { transfer_id: props.transfer.id } },
          body: a,
        }),
      ),
    onSuccess: props.onDone,
  });
  const Q = (k: keyof typeof a, text: string) => (
    <fieldset className="field" style={{ border: "none", padding: 0 }}>
      <legend style={{ fontWeight: 600 }}>{text}</legend>
      <div className="row">
        <label className="row">
          <input type="radio" name={k} checked={a[k]} onChange={() => setA({ ...a, [k]: true })} /> Yes
        </label>
        <label className="row">
          <input type="radio" name={k} checked={!a[k]} onChange={() => setA({ ...a, [k]: false })} /> No
        </label>
      </div>
    </fieldset>
  );
  return (
    <div className="stack">
      <div className="alert warning">
        <strong>A few safety questions.</strong> This payment has signs we often see in scams. Your answers help us
        protect you.
      </div>
      {Q("asked_to_move_money", "Has someone asked you to move money to keep it safe?")}
      {Q("contacted_unexpectedly", "Did someone you don't know contact you unexpectedly about this payment?")}
      {Q("promised_returns", "Were you promised unusually high or guaranteed returns?")}
      <div>
        <button type="button" className="btn" onClick={() => submit.mutate()} disabled={submit.isPending}>
          Submit answers
        </button>
      </div>
      {submit.isError && <ErrorState {...errorInfoFrom(submit.error)} />}
    </div>
  );
}

function NewTransfer() {
  const qc = useQueryClient();
  const toast = useToast();
  const { analytics } = useAnalytics();
  const accounts = useQuery({
    queryKey: ["accounts"],
    queryFn: async () => data(await api.payments.GET("/v1/accounts")),
  });
  const payees = useQuery({ queryKey: ["payees"], queryFn: async () => data(await api.payments.GET("/v1/payees")) });
  const [step, setStep] = useState(0);
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [amountText, setAmountText] = useState("");
  const [reference, setReference] = useState("");
  const [transfer, setTransfer] = useState<Transfer | null>(null);
  const [key] = useState(idempotencyKey);
  const source = from || accounts.data?.items[0]?.id || "";
  const amount = parseRupeesToMinor(amountText);
  const ownTargets = (accounts.data?.items ?? []).filter((a) => a.id !== source);
  const usable = (payees.data?.items ?? []).filter((p) => p.status === "ACTIVE" || p.status === "COOLING");
  const isOwn = to.startsWith("own:");
  const payee = usable.find((p) => p.id === to);
  const status = useLiveStatus(transfer?.id ?? null, transfer?.status);

  const create = useMutation({
    mutationFn: async () =>
      data(
        await api.payments.POST("/v1/transfers", {
          params: { header: { "Idempotency-Key": key } },
          body: {
            source_account_id: source,
            amount: { amount_minor: amount!, currency: "INR" },
            reference,
            ...(isOwn ? { destination_account_id: to.slice(4) } : { payee_id: to }),
          },
        }),
      ),
    onSuccess: (t) => {
      setTransfer(t);
      analytics.track("click", { element_id: "transfer-review-confirm", properties: { step: 3 } });
      setStep(t.next_action === "QUESTIONNAIRE" ? 4 : t.next_action === "OTP" ? 5 : 6);
    },
  });
  const confirm = useMutation({
    mutationFn: async (otp: string) =>
      data(
        await api.payments.POST("/v1/transfers/{transfer_id}/confirm", {
          params: { path: { transfer_id: transfer!.id }, header: { "Idempotency-Key": idempotencyKey() } },
          body: { otp },
        }),
      ),
    onSuccess: (t) => {
      setTransfer(t);
      setStep(6);
      void qc.invalidateQueries({ queryKey: ["transfers"] });
    },
  });
  const cancel = useMutation({
    mutationFn: async () =>
      data(
        await api.payments.POST("/v1/transfers/{transfer_id}/cancel", {
          params: { path: { transfer_id: transfer!.id } },
        }),
      ),
    onSuccess: (t) => {
      setTransfer(t);
      setStep(6);
      toast("Transfer cancelled. No money has left your account.");
    },
  });

  const steps = ["From", "To", "Amount", "Review", "Safety check", "OTP", "Status"];
  return (
    <Card title="New transfer">
      <Stepper steps={steps} current={step} />
      {step <= 2 && (
        <form
          className="stack"
          onSubmit={(e) => {
            e.preventDefault();
            if (step < 2) setStep(step + 1);
            else if (amount && amount > 0) setStep(3);
          }}
        >
          {step === 0 && (
            <Field label="From account">
              {({ id }) => (
                <select id={id} value={source} onChange={(e) => setFrom(e.target.value)}>
                  {accounts.data?.items.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.nickname ?? a.type.toLowerCase()} ••{a.last4} — {formatMoney(a.available_balance)} available
                    </option>
                  ))}
                </select>
              )}
            </Field>
          )}
          {step === 1 && (
            <Field label="Send to" hint="Payees in their 24-hour cooling period can receive up to ₹50,000.">
              {({ id, describedBy }) => (
                <select
                  id={id}
                  value={to}
                  aria-describedby={describedBy}
                  onChange={(e) => setTo(e.target.value)}
                  required
                >
                  <option value="">Choose a recipient</option>
                  {ownTargets.length > 0 && (
                    <optgroup label="My accounts">
                      {ownTargets.map((a) => (
                        <option key={a.id} value={`own:${a.id}`}>
                          {a.nickname ?? a.type.toLowerCase()} ••{a.last4}
                        </option>
                      ))}
                    </optgroup>
                  )}
                  <optgroup label="Payees">
                    {usable.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.display_name} ••{p.last4}
                        {p.status === "COOLING" ? " (cooling period)" : ""}
                      </option>
                    ))}
                  </optgroup>
                </select>
              )}
            </Field>
          )}
          {step === 2 && (
            <>
              <Field
                label="Amount (₹)"
                error={amountText && !amount ? "Enter an amount like 2500 or 2500.50" : undefined}
              >
                {({ id, describedBy, invalid }) => (
                  <input
                    id={id}
                    inputMode="decimal"
                    value={amountText}
                    aria-invalid={invalid}
                    aria-describedby={describedBy}
                    onChange={(e) => setAmountText(e.target.value)}
                    required
                  />
                )}
              </Field>
              <Field label="Reference (optional)">
                {({ id }) => (
                  <input id={id} maxLength={35} value={reference} onChange={(e) => setReference(e.target.value)} />
                )}
              </Field>
            </>
          )}
          <div className="row">
            {step > 0 && (
              <button type="button" className="btn secondary" onClick={() => setStep(step - 1)}>
                Back
              </button>
            )}
            <button type="submit" className="btn" disabled={(step === 1 && !to) || (step === 2 && !amount)}>
              {step === 2 ? "Review" : "Next"}
            </button>
          </div>
        </form>
      )}
      {step === 3 && (
        <div className="stack" aria-live="polite">
          <h3>Check the details</h3>
          <dl className="grid grid-2">
            <div>
              <dt className="small muted">Amount</dt>
              <dd>
                <strong>{amount ? formatMoney(amount) : ""}</strong>
              </dd>
            </div>
            <div>
              <dt className="small muted">To</dt>
              <dd>{isOwn ? "Your own account" : `${payee?.display_name ?? ""} ••${payee?.last4 ?? ""}`}</dd>
            </div>
            {payee && (
              <div>
                <dt className="small muted">Name check</dt>
                <dd>{payee.name_check_result.replace(/_/g, " ").toLowerCase()}</dd>
              </div>
            )}
            <div>
              <dt className="small muted">Fees</dt>
              <dd>{payee && !payee.is_internal ? "₹2.50 under ₹10,000, ₹5 from ₹10,000, plus 18% GST" : "Free"}</dd>
            </div>
          </dl>
          <p className="small muted">We check every payment for fraud before it leaves your account.</p>
          {create.isError && <ErrorState {...errorInfoFrom(create.error)} />}
          <div className="row">
            <button type="button" className="btn secondary" onClick={() => setStep(2)}>
              Back
            </button>
            <button type="button" className="btn" disabled={create.isPending} onClick={() => create.mutate()}>
              {create.isPending ? "Checking…" : `Confirm and send ${amount ? formatMoney(amount) : ""}`}
            </button>
          </div>
        </div>
      )}
      {step === 4 && transfer && (
        <Questionnaire
          transfer={transfer}
          onDone={(t) => {
            setTransfer(t);
            setStep(t.next_action === "OTP" ? 5 : 6);
          }}
        />
      )}
      {step === 5 && transfer && (
        <div className="stack">
          {transfer.risk_messages && transfer.risk_messages.length > 0 && (
            <div className="alert warning">
              {transfer.risk_messages.map((m) => (
                <p key={m} style={{ margin: 0 }}>
                  {m}
                </p>
              ))}
            </div>
          )}
          <p>
            Enter the one-time password for <strong>{formatMoney(transfer.amount)}</strong>
            {transfer.fee.amount_minor > 0 && (
              <>
                {" "}
                (fee {formatMoney(transfer.fee)} + GST {formatMoney(transfer.tax)})
              </>
            )}
            . It only works for this payment.
          </p>
          <p className="small muted">
            We emailed a 6-digit code to your registered email address. This is not the code from your authenticator
            app, which is only used to sign in.
          </p>
          <OtpInput onComplete={(c) => confirm.mutate(c)} disabled={confirm.isPending} />
          {confirm.isError && <ErrorState {...errorInfoFrom(confirm.error)} />}
          <div className="row">
            <button
              type="button"
              className="btn ghost"
              onClick={() =>
                void api.payments
                  .POST("/v1/transfers/{transfer_id}/otp/resend", { params: { path: { transfer_id: transfer.id } } })
                  .then(() => toast("A new code is on its way."))
              }
            >
              Resend code
            </button>
            <button type="button" className="btn secondary" onClick={() => cancel.mutate()}>
              Cancel transfer
            </button>
          </div>
        </div>
      )}
      {step === 6 && transfer && (
        <div className="stack">
          <div
            role="status"
            aria-live="polite"
            className={`alert ${status === "COMPLETED" ? "success" : status && ["BLOCKED", "REVERSED"].includes(status) ? "danger" : "info"}`}
          >
            <strong data-testid="transfer-status">{STATUS_TEXT[status ?? ""] ?? status}</strong>
            {transfer.risk_messages?.map((m) => (
              <p key={m} style={{ margin: "4px 0 0" }}>
                {m}
              </p>
            ))}
          </div>
          <button
            type="button"
            className="btn secondary"
            onClick={() => {
              setTransfer(null);
              setStep(0);
              setAmountText("");
              setTo("");
            }}
          >
            Make another transfer
          </button>
        </div>
      )}
    </Card>
  );
}

export default function TransferPage() {
  useDocumentTitle("Transfer");
  const [open, setOpen] = useState<Transfer | null>(null);
  const history = useQuery({
    queryKey: ["transfers"],
    queryFn: async () => data(await api.payments.GET("/v1/transfers", { params: { query: { limit: 50 } } })),
  });
  const detail = useQuery({
    enabled: Boolean(open),
    queryKey: ["transfer", open?.id],
    queryFn: async () =>
      data(await api.payments.GET("/v1/transfers/{transfer_id}", { params: { path: { transfer_id: open!.id } } })),
  });
  return (
    <div className="stack">
      <PageTitle title="Transfer money" lead="Between your accounts, to Aurora customers or to other banks." />
      <NewTransfer />
      <Card title="Transfer history">
        <Loadable query={history} isEmpty={(d) => !d.items.length} empty={{ title: "No transfers yet" }}>
          {(d) => (
            <DataTable
              caption="Your transfers"
              captionHidden
              rows={d.items}
              rowKey={(t) => t.id}
              onRowClick={setOpen}
              columns={[
                {
                  key: "date",
                  header: "Date",
                  render: (t) => formatDate(t.created_at),
                  sortValue: (t) => t.created_at,
                },
                { key: "type", header: "Type", render: (t) => t.type.toLowerCase() },
                { key: "ref", header: "Reference", render: (t) => t.reference || "—" },
                { key: "status", header: "Status", render: (t) => <StatusBadge status={t.status} /> },
                {
                  key: "amt",
                  header: "Amount",
                  numeric: true,
                  render: (t) => <Money value={t.amount} />,
                  sortValue: (t) => t.amount.amount_minor,
                },
              ]}
            />
          )}
        </Loadable>
      </Card>
      {open && (
        <Card
          title="Status timeline"
          action={
            <button type="button" className="btn ghost" onClick={() => setOpen(null)}>
              Close
            </button>
          }
        >
          <Loadable query={detail}>
            {(t) => (
              <Timeline
                items={(t.events ?? []).map((e, i) => ({
                  id: String(i),
                  title: STATUS_TEXT[e.to_status] ?? e.to_status,
                  meta: formatDateTime(e.occurred_at),
                  body: e.reason ?? undefined,
                }))}
              />
            )}
          </Loadable>
        </Card>
      )}
    </div>
  );
}
