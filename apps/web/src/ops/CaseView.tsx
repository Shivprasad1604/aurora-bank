import { data, errorInfoFrom, idempotencyKey } from "@aurora/api-client";
import {
  Card,
  ChartCard,
  ConfirmDialog,
  ErrorState,
  Field,
  formatDateTime,
  formatMoney,
  Money,
  StatusBadge,
  Timeline,
  useToast,
  type MoneyValue,
} from "@aurora/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useParams } from "react-router-dom";
import { Loadable, PageTitle, useDocumentTitle } from "../lib/query";
import { api, useMe } from "../lib/session";

type Obj = Record<string, unknown>;
const s = (v: unknown) => (v === null || v === undefined ? "—" : String(v));
/** Notes show their text; action events show which action (labels match the buttons). */
function timelineBody(payload: Record<string, unknown> | undefined): string | undefined {
  if (!payload) return undefined;
  if (typeof payload["text"] === "string") return payload["text"];
  const action = payload["action"];
  if (typeof action === "string" && action in ACTION_LABEL) return ACTION_LABEL[action as Action];
  return undefined;
}

type Action = "RELEASE_PAYMENT" | "REJECT_PAYMENT" | "BLOCK_PAYEE" | "FREEZE" | "UNFREEZE" | "REIMBURSE";
const ACTION_LABEL: Record<Action, string> = {
  RELEASE_PAYMENT: "Release held transfer",
  REJECT_PAYMENT: "Reject transfer (return funds)",
  BLOCK_PAYEE: "Block payee account",
  FREEZE: "Freeze outgoing payments",
  UNFREEZE: "Unfreeze (supervisor)",
  REIMBURSE: "Reimburse customer (needs approval)",
};

function Explain(props: { assessmentId: string }) {
  const q = useQuery({
    queryKey: ["explain", props.assessmentId],
    queryFn: async () =>
      data(
        await api.risk.GET("/v1/assessments/{assessment_id}/explain", {
          params: { path: { assessment_id: props.assessmentId } },
        }),
      ),
  });
  return (
    <Loadable query={q} lines={3}>
      {(e) => {
        const shap = (e.shap ?? []) as Obj[];
        const top = shap.slice(0, 8);
        return (
          <div className="stack">
            <p>{e.summary}</p>
            <ul className="small">
              {e.reasons.map((r) => (
                <li key={`${r.code}-${r.text}`}>
                  <code>{r.code}</code> {r.text}
                </li>
              ))}
            </ul>
            {top.length > 0 && (
              <ChartCard
                title={`Biggest model driver: ${s(top[0]?.["feature"])}`}
                subtitle="SHAP contribution to the fraud score (positive raises risk)"
                categories={top.map((x) => s(x["feature"]))}
                series={[{ name: "Contribution", values: top.map((x) => Number(x["contribution"] ?? 0)) }]}
                xLabel="Contribution (log-odds)"
                yLabel="Feature"
                format={(v) => v.toFixed(2)}
                horizontal
                height={260}
              />
            )}
          </div>
        );
      }}
    </Loadable>
  );
}

export default function CaseView() {
  useDocumentTitle("Case");
  const { caseId = "" } = useParams();
  const qc = useQueryClient();
  const toast = useToast();
  const me = useMe();
  const isSupervisor = me.data?.roles.includes("FRAUD_SUPERVISOR") ?? false;
  const canAct = (me.data?.roles ?? []).some((r) => r === "FRAUD_ANALYST" || r === "FRAUD_SUPERVISOR");
  const q = useQuery({
    queryKey: ["case", caseId],
    queryFn: async () =>
      data(await api.payments.GET("/v1/ops/cases/{case_id}", { params: { path: { case_id: caseId } } })),
  });
  const refresh = () => void qc.invalidateQueries({ queryKey: ["case", caseId] });
  const [note, setNote] = useState("");
  const [pending, setPending] = useState<Action | null>(null);
  const [chosenTransfer, setChosenTransfer] = useState<string | null>(null);
  const [closing, setClosing] = useState(false);
  const [outcome, setOutcome] = useState<"GENUINE" | "FRAUD_ATO" | "SCAM_APP">("GENUINE");
  const [revealReason, setRevealReason] = useState("");
  const [revealed, setRevealed] = useState<Obj | null>(null);

  const addNote = useMutation({
    mutationFn: async () =>
      api.payments.POST("/v1/ops/cases/{case_id}/notes", {
        params: { path: { case_id: caseId } },
        body: { text: note },
      }),
    onSuccess: () => {
      setNote("");
      refresh();
    },
  });
  const act = useMutation({
    mutationFn: async ({ action, params }: { action: Action; params: Record<string, unknown> }) =>
      data(
        await api.payments.POST("/v1/ops/cases/{case_id}/actions", {
          params: { path: { case_id: caseId }, header: { "Idempotency-Key": idempotencyKey() } },
          body: { action, params },
        }),
      ),
    onSuccess: (r) => {
      setPending(null);
      toast(r.status === "PENDING_APPROVAL" ? "Sent for supervisor approval." : "Action completed.");
      refresh();
    },
  });
  const close = useMutation({
    mutationFn: async () =>
      data(
        await api.payments.POST("/v1/ops/cases/{case_id}/close", {
          params: { path: { case_id: caseId } },
          body: { outcome, notes: note },
        }),
      ),
    onSuccess: (r) => {
      setClosing(false);
      toast(
        (r as Obj)["status"] === "PENDING_APPROVAL"
          ? "Closure needs a second supervisor (over ₹1,00,000)."
          : "Case closed.",
      );
      refresh();
    },
  });
  const reveal = useMutation({
    mutationFn: async (customerId: string) =>
      data(
        await api.payments.POST("/v1/ops/customers/{customer_id}/reveal", {
          params: { path: { customer_id: customerId } },
          body: { reason: revealReason },
        }),
      ),
    onSuccess: (r) => setRevealed(r as unknown as Obj),
  });

  return (
    <Loadable query={q} lines={8}>
      {(c) => {
        const kase = c.case as Obj;
        const customer = c.customer as Obj;
        const transfers = c.transfers as Obj[];
        const open = s(kase["status"]) !== "CLOSED";
        // A case can gather several of the customer's transfers. Payment actions apply to the one
        // the analyst picks (default: the newest still on hold); a reimbursement proposes the
        // full amount at risk for a supervisor to approve.
        const newestFirst = [...transfers].sort((a, b) => s(b["created_at"]).localeCompare(s(a["created_at"])));
        const defaultTarget = newestFirst.find((t) => s(t["status"]) === "HELD") ?? newestFirst[0];
        const targetId = chosenTransfer ?? (defaultTarget ? s(defaultTarget["id"]) : undefined);
        const paramsFor = (a: Action): Record<string, unknown> =>
          a === "REIMBURSE"
            ? { amount_minor: Number(kase["amount_at_risk_minor"]) }
            : a === "FREEZE" || a === "UNFREEZE"
              ? {}
              : { transfer_id: targetId };
        return (
          <div className="stack">
            <PageTitle
              title={`Case ${s(kase["id"]).slice(0, 8)}`}
              lead={
                <span className="row">
                  <StatusBadge status={s(kase["status"])} /> <StatusBadge status={s(kase["priority"])} /> opened{" "}
                  {formatDateTime(s(kase["created_at"]))}
                </span>
              }
            />
            <div className="grid grid-2">
              <Card title="Customer">
                <dl className="stack">
                  <div>
                    <dt className="small muted">Name</dt>
                    <dd>{revealed ? s(revealed["display_name"]) : s(customer["masked_name"])}</dd>
                  </div>
                  <div>
                    <dt className="small muted">Tier · city</dt>
                    <dd>
                      {s(customer["tier"])} · {s(customer["city"])}
                    </dd>
                  </div>
                  <div>
                    <dt className="small muted">Outgoing payments</dt>
                    <dd>
                      {customer["outgoing_frozen"] ? (
                        <StatusBadge status="FROZEN" tone="danger" label="frozen" />
                      ) : (
                        "active"
                      )}
                    </dd>
                  </div>
                  {revealed && (
                    <div>
                      <dt className="small muted">Contact (revealed, audited)</dt>
                      <dd>
                        {s(revealed["email"])} · {s(revealed["phone"])}
                      </dd>
                    </div>
                  )}
                </dl>
                {!revealed && (
                  <form
                    className="row"
                    onSubmit={(e) => {
                      e.preventDefault();
                      reveal.mutate(s(customer["customer_id"]));
                    }}
                  >
                    <Field label="Reason to reveal contact details" hint="At least 10 characters; this is audited.">
                      {({ id, describedBy }) => (
                        <input
                          id={id}
                          aria-describedby={describedBy}
                          value={revealReason}
                          onChange={(e) => setRevealReason(e.target.value)}
                          minLength={10}
                        />
                      )}
                    </Field>
                    <button type="submit" className="btn secondary" disabled={revealReason.trim().length < 10}>
                      Reveal
                    </button>
                  </form>
                )}
                {reveal.isError && <ErrorState {...errorInfoFrom(reveal.error)} />}
              </Card>
              <Card title="Customer response">
                {(c.alerts as Obj[]).map((a) => (
                  <p key={s(a["id"])}>
                    Alert {s(a["id"]).slice(0, 8)}:{" "}
                    <strong>{s(a["customer_response"]).replace(/_/g, " ").toLowerCase()}</strong> ·{" "}
                    <StatusBadge status={s(a["status"])} />
                  </p>
                ))}
              </Card>
            </div>
            {transfers.map((t) => {
              const payee = t["payee"] as Obj | null;
              return (
                <Card
                  key={s(t["id"])}
                  title={
                    <>
                      Transfer <Money value={t["amount"] as MoneyValue} /> <StatusBadge status={s(t["status"])} />
                    </>
                  }
                >
                  <div className="grid grid-2">
                    <div>
                      {payee && (
                        <dl className="stack">
                          <div>
                            <dt className="small muted">Payee</dt>
                            <dd>
                              {s(payee["display_name"])} ••{s(payee["last4"])} · {s(payee["bank_code"])}
                            </dd>
                          </div>
                          <div>
                            <dt className="small muted">Name check</dt>
                            <dd>{s(payee["name_check_result"]).replace(/_/g, " ").toLowerCase()}</dd>
                          </div>
                          <div>
                            <dt className="small muted">Payee added</dt>
                            <dd>{formatDateTime(s(payee["created_at"]))}</dd>
                          </div>
                          <div>
                            <dt className="small muted">Reputation</dt>
                            <dd>
                              {s(payee["reputation_reports"])} confirmed reports{payee["blocked"] ? " · blocked" : ""}
                            </dd>
                          </div>
                        </dl>
                      )}
                      <h3>Status timeline</h3>
                      <Timeline
                        items={((t["events"] as Obj[]) ?? []).map((e, i) => ({
                          id: String(i),
                          title: s(e["to_status"]).replace(/_/g, " ").toLowerCase(),
                          meta: formatDateTime(s(e["occurred_at"])),
                          body: e["reason"] ? s(e["reason"]) : undefined,
                        }))}
                      />
                    </div>
                    <div>
                      {t["risk_assessment_id"] ? (
                        <Explain assessmentId={s(t["risk_assessment_id"])} />
                      ) : (
                        <p className="muted">No risk assessment linked.</p>
                      )}
                    </div>
                  </div>
                </Card>
              );
            })}
            {canAct && open && (
              <Card title="Actions">
                {newestFirst.length > 1 && (
                  <Field label="Transfer to act on" hint="Release, reject and block-payee apply to this transfer.">
                    {({ id, describedBy }) => (
                      <select
                        id={id}
                        aria-describedby={describedBy}
                        value={targetId}
                        onChange={(e) => setChosenTransfer(e.target.value)}
                      >
                        {newestFirst.map((t) => (
                          <option key={s(t["id"])} value={s(t["id"])}>
                            {formatMoney(t["amount"] as MoneyValue)} · {s(t["status"]).toLowerCase()} ·{" "}
                            {formatDateTime(s(t["created_at"]))}
                          </option>
                        ))}
                      </select>
                    )}
                  </Field>
                )}
                <div className="row">
                  {(Object.keys(ACTION_LABEL) as Action[])
                    .filter((a) => a !== "UNFREEZE" || isSupervisor)
                    .map((a) => (
                      <button
                        key={a}
                        type="button"
                        className={`btn ${a === "RELEASE_PAYMENT" ? "" : "secondary"}`}
                        onClick={() => setPending(a)}
                      >
                        {ACTION_LABEL[a]}
                      </button>
                    ))}
                  <button type="button" className="btn danger" onClick={() => setClosing(true)}>
                    Close case
                  </button>
                </div>
                {act.isError && <ErrorState {...errorInfoFrom(act.error)} />}
                {close.isError && <ErrorState {...errorInfoFrom(close.error)} />}
              </Card>
            )}
            <div className="grid grid-2">
              <Card title="Notes">
                {canAct && open && (
                  <form
                    className="stack"
                    onSubmit={(e) => {
                      e.preventDefault();
                      if (note.trim()) addNote.mutate();
                    }}
                  >
                    <Field label="Add a note">
                      {({ id }) => (
                        <textarea
                          id={id}
                          rows={3}
                          maxLength={2000}
                          value={note}
                          onChange={(e) => setNote(e.target.value)}
                        />
                      )}
                    </Field>
                    <div>
                      <button type="submit" className="btn secondary" disabled={!note.trim()}>
                        Add note
                      </button>
                    </div>
                  </form>
                )}
                <h3>Actions taken</h3>
                <ul className="small">
                  {(c.actions as Obj[]).map((a) => (
                    <li key={s(a["id"])}>
                      {s(a["action"]).replace(/_/g, " ").toLowerCase()} — <StatusBadge status={s(a["status"])} /> by{" "}
                      {s(a["maker_id"])}
                      {a["checker_id"] ? `, approved by ${s(a["checker_id"])}` : ""}
                    </li>
                  ))}
                </ul>
              </Card>
              <Card title="Case timeline">
                <Timeline
                  items={(c.timeline as Obj[]).map((e, i) => ({
                    id: String(i),
                    title: s(e["type"]).replace(/_/g, " ").toLowerCase(),
                    meta: `${formatDateTime(s(e["occurred_at"]))} · ${s(e["actor"])}`,
                    body: timelineBody(e["payload"] as Obj | undefined),
                  }))}
                />
              </Card>
            </div>
            <ConfirmDialog
              open={pending !== null}
              title={pending ? ACTION_LABEL[pending] : ""}
              confirmLabel="Confirm"
              busy={act.isPending}
              onCancel={() => setPending(null)}
              onConfirm={() => pending && act.mutate({ action: pending, params: paramsFor(pending) })}
            >
              <p>This is recorded in the case timeline and the audit log.</p>
            </ConfirmDialog>
            <ConfirmDialog
              open={closing}
              title="Close this case"
              confirmLabel="Close case"
              tone="danger"
              busy={close.isPending}
              onCancel={() => setClosing(false)}
              onConfirm={() => close.mutate()}
            >
              <Field label="Outcome">
                {({ id }) => (
                  <select id={id} value={outcome} onChange={(e) => setOutcome(e.target.value as typeof outcome)}>
                    <option value="GENUINE">Genuine (false positive)</option>
                    <option value="FRAUD_ATO">Fraud — account takeover</option>
                    <option value="SCAM_APP">Fraud — authorised push-payment scam</option>
                  </select>
                )}
              </Field>
              <p className="small muted">Cases above ₹1,00,000 need a second supervisor to approve the closure.</p>
            </ConfirmDialog>
          </div>
        );
      }}
    </Loadable>
  );
}
