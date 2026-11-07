import { data, errorInfoFrom, idempotencyKey, type PaymentsSchemas } from "@aurora/api-client";
import {
  Card,
  ConfirmDialog,
  DataTable,
  ErrorState,
  Field,
  OtpInput,
  StatusBadge,
  Stepper,
  useToast,
} from "@aurora/ui";
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { Loadable, PageTitle, useDocumentTitle } from "../lib/query";
import { api, useAnalytics } from "../lib/session";

type Payee = PaymentsSchemas["schemas"]["Payee"];
type NameCheck = PaymentsSchemas["schemas"]["NameCheckResult"];

const schema = z.object({
  display_name: z.string().trim().min(2, "Enter the name on the account").max(70),
  account_number: z.string().regex(/^\d{9,18}$/, "Account numbers have 9–18 digits"),
  bank_code: z
    .string()
    .trim()
    .toUpperCase()
    .regex(/^[A-Z]{4}0[A-Z0-9]{6}$/, "IFSC looks like ABCD0123456"),
});
type Form = z.infer<typeof schema>;

export function Countdown(props: { until: string }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 60_000);
    return () => clearInterval(t);
  }, []);
  const ms = new Date(props.until).getTime() - now;
  if (ms <= 0) return <span>active now</span>;
  const h = Math.floor(ms / 3_600_000);
  const m = Math.floor((ms % 3_600_000) / 60_000);
  return (
    <span>
      active in {h}h {m}m (₹50,000 limit until then)
    </span>
  );
}

function AddPayee(props: { onDone: () => void }) {
  const [step, setStep] = useState(0);
  const [check, setCheck] = useState<NameCheck | null>(null);
  const [ack, setAck] = useState(false);
  const [pending, setPending] = useState<{ payee_id: string } | null>(null);
  const [error, setError] = useState<{ message: string; referenceId: string | null } | null>(null);
  const toast = useToast();
  const { analytics } = useAnalytics();
  const form = useForm<Form>({ resolver: zodResolver(schema), mode: "onBlur" });
  const { errors } = form.formState;

  const nameCheck = useMutation({
    mutationFn: async (v: Form) => data(await api.payments.POST("/v1/payees/name-check", { body: v })),
    onSuccess: (r) => {
      setCheck(r);
      setStep(1);
      analytics.track("click", { element_id: "payee-name-check", properties: { result: r.result } });
    },
    onError: (e) => setError(errorInfoFrom(e)),
  });
  const start = useMutation({
    mutationFn: async () => {
      const v = form.getValues();
      return data(
        await api.payments.POST("/v1/payees", {
          params: { header: { "Idempotency-Key": idempotencyKey() } },
          body: {
            ...v,
            no_match_acknowledged: check?.result === "NO_MATCH" ? ack : false,
            close_match_confirmed: check?.result === "CLOSE_MATCH" ? ack : false,
          },
        }),
      );
    },
    onSuccess: (r) => {
      setPending(r);
      setStep(3);
    },
    onError: (e) => setError(errorInfoFrom(e)),
  });
  const confirm = useMutation({
    mutationFn: async (otp: string) =>
      data(
        await api.payments.POST("/v1/payees/{payee_id}/confirm", {
          params: { path: { payee_id: pending!.payee_id }, header: { "Idempotency-Key": idempotencyKey() } },
          body: { otp },
        }),
      ),
    onSuccess: () => {
      setStep(4);
      toast("Payee added. A 24-hour cooling period has started.");
      props.onDone();
    },
    onError: (e) => setError(errorInfoFrom(e)),
  });

  const needsAck = check && (check.result === "NO_MATCH" || check.result === "CLOSE_MATCH");
  return (
    <Card title="Add a payee">
      <Stepper steps={["Details", "Name check", "Warnings", "OTP", "Done"]} current={step} />
      {error && <ErrorState message={error.message} referenceId={error.referenceId} />}
      {step === 0 && (
        <form
          className="stack"
          noValidate
          onSubmit={form.handleSubmit((v) => {
            setError(null);
            nameCheck.mutate(v);
          })}
        >
          <Field label="Name on the account" error={errors.display_name?.message}>
            {({ id, describedBy, invalid }) => (
              <input
                id={id}
                autoComplete="off"
                aria-invalid={invalid}
                aria-describedby={describedBy}
                {...form.register("display_name")}
              />
            )}
          </Field>
          <Field label="Account number" error={errors.account_number?.message}>
            {({ id, describedBy, invalid }) => (
              <input
                id={id}
                inputMode="numeric"
                autoComplete="off"
                aria-invalid={invalid}
                aria-describedby={describedBy}
                {...form.register("account_number")}
              />
            )}
          </Field>
          <Field label="IFSC code" hint="11 characters, for example HDFC0001234" error={errors.bank_code?.message}>
            {({ id, describedBy, invalid }) => (
              <input
                id={id}
                autoComplete="off"
                aria-invalid={invalid}
                aria-describedby={describedBy}
                {...form.register("bank_code")}
              />
            )}
          </Field>
          <div>
            <button type="submit" className="btn" disabled={nameCheck.isPending}>
              {nameCheck.isPending ? "Checking name…" : "Check name"}
            </button>
          </div>
        </form>
      )}
      {step === 1 && check && (
        <div className="stack" aria-live="polite">
          <div
            className={`alert ${check.result === "MATCH" ? "success" : check.result === "CLOSE_MATCH" ? "warning" : "danger"}`}
          >
            <strong>
              {check.result === "MATCH" && "Name matches the account."}
              {check.result === "CLOSE_MATCH" &&
                `Close match: the bank has "${check.matched_name_masked ?? "a similar name"}".`}
              {check.result === "NO_MATCH" && "The name does not match this account."}
              {check.result === "NOT_FOUND" && "We could not find this account."}
            </strong>
            {check.warning && <p>{check.warning}</p>}
          </div>
          <div className="row">
            <button type="button" className="btn secondary" onClick={() => setStep(0)}>
              Edit details
            </button>
            {check.result !== "NOT_FOUND" && (
              <button type="button" className="btn" onClick={() => (needsAck ? setStep(2) : start.mutate())}>
                Continue
              </button>
            )}
          </div>
        </div>
      )}
      {step === 2 && (
        <div className="stack">
          <div className="alert danger">
            <strong>Stop and check.</strong> Scammers often give a name that does not match the account. If someone
            asked you to pay this account, call them on a number you already trust before you continue.
          </div>
          <label className="row">
            <input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} />I understand the risk and
            still want to add this payee.
          </label>
          <div className="row">
            <button type="button" className="btn secondary" onClick={() => setStep(0)}>
              Go back
            </button>
            <button
              type="button"
              className="btn danger"
              disabled={!ack || start.isPending}
              onClick={() => start.mutate()}
            >
              Add anyway
            </button>
          </div>
        </div>
      )}
      {step === 3 && (
        <div className="stack">
          <p>We've sent a one-time password to confirm this payee. It expires in 5 minutes.</p>
          <OtpInput onComplete={(c) => confirm.mutate(c)} disabled={confirm.isPending} />
          <button
            type="button"
            className="btn ghost"
            onClick={() =>
              void api.payments
                .POST("/v1/payees/{payee_id}/otp/resend", { params: { path: { payee_id: pending!.payee_id } } })
                .then(() => toast("A new code is on its way."))
            }
          >
            Resend code
          </button>
        </div>
      )}
      {step === 4 && (
        <div className="alert success" role="status">
          Payee added. For your safety, transfers to them are limited to ₹50,000 for the next 24 hours.
        </div>
      )}
    </Card>
  );
}

export default function Payees() {
  useDocumentTitle("Payees");
  const qc = useQueryClient();
  const toast = useToast();
  const [adding, setAdding] = useState(false);
  const [deleting, setDeleting] = useState<Payee | null>(null);
  const q = useQuery({ queryKey: ["payees"], queryFn: async () => data(await api.payments.GET("/v1/payees")) });
  const del = useMutation({
    mutationFn: async (id: string) =>
      api.payments.DELETE("/v1/payees/{payee_id}", { params: { path: { payee_id: id } } }),
    onSuccess: () => {
      toast("Payee deleted.");
      setDeleting(null);
      void qc.invalidateQueries({ queryKey: ["payees"] });
    },
  });
  return (
    <div className="stack">
      <PageTitle
        title="Payees"
        lead="People and accounts you can send money to."
        action={
          !adding && (
            <button type="button" className="btn" onClick={() => setAdding(true)}>
              Add payee
            </button>
          )
        }
      />
      {adding && <AddPayee onDone={() => void qc.invalidateQueries({ queryKey: ["payees"] })} />}
      <Card title="Your payees">
        <Loadable
          query={q}
          isEmpty={(d) => !d.items.length}
          empty={{ title: "No payees yet", body: "Add someone to start sending money." }}
        >
          {(d) => (
            <DataTable
              caption="Your payees"
              captionHidden
              rows={d.items.filter((p) => p.status !== "DELETED")}
              rowKey={(p) => p.id}
              columns={[
                { key: "name", header: "Name", render: (p) => p.display_name, sortValue: (p) => p.display_name },
                { key: "acct", header: "Account", render: (p) => `••${p.last4} · ${p.bank_code}` },
                {
                  key: "check",
                  header: "Name check",
                  render: (p) => p.name_check_result.replace(/_/g, " ").toLowerCase(),
                },
                {
                  key: "status",
                  header: "Status",
                  render: (p) => (
                    <div>
                      <StatusBadge status={p.status} />
                      {p.status === "COOLING" && p.cooling_until && (
                        <div className="small muted">
                          <Countdown until={p.cooling_until} />
                        </div>
                      )}
                    </div>
                  ),
                },
                {
                  key: "act",
                  header: "Actions",
                  render: (p) => (
                    <button type="button" className="btn ghost small" onClick={() => setDeleting(p)}>
                      Delete<span className="sr-only"> {p.display_name}</span>
                    </button>
                  ),
                },
              ]}
            />
          )}
        </Loadable>
      </Card>
      <ConfirmDialog
        open={deleting !== null}
        title="Delete this payee?"
        confirmLabel="Delete payee"
        tone="danger"
        busy={del.isPending}
        onCancel={() => setDeleting(null)}
        onConfirm={() => deleting && del.mutate(deleting.id)}
      >
        {deleting && (
          <p>
            You won't be able to send money to {deleting.display_name} (••{deleting.last4}) until you add them again.
          </p>
        )}
      </ConfirmDialog>
    </div>
  );
}
