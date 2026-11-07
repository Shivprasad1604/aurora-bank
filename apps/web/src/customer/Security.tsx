import { data, errorInfoFrom } from "@aurora/api-client";
import { Card, ConfirmDialog, ErrorState, formatDateTime, Money, StatusBadge, useToast } from "@aurora/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Loadable, PageTitle, useDocumentTitle } from "../lib/query";
import { api } from "../lib/session";

const TIPS = [
  "Aurora will never ask for your OTP, password or PIN — not by phone, SMS or email.",
  "Be wary of urgency: scammers pressure you to act before you can think.",
  "If a payee's name doesn't match the account, stop and check with them on a number you trust.",
  "Never install screen-sharing apps because someone asked you to.",
  "Guaranteed or very high returns are a warning sign of investment scams.",
];

export default function Security() {
  useDocumentTitle("Security centre");
  const qc = useQueryClient();
  const toast = useToast();
  const [freezeOpen, setFreezeOpen] = useState(false);
  // Alerts are raised asynchronously after a held payment, so keep the list fresh.
  const alerts = useQuery({
    queryKey: ["alerts"],
    queryFn: async () => data(await api.payments.GET("/v1/alerts")),
    refetchInterval: 15_000,
  });
  const events = useQuery({
    queryKey: ["security-events"],
    queryFn: async () => data(await api.payments.GET("/v1/security/events")),
  });
  const respond = useMutation({
    mutationFn: async (v: { id: string; response: "CONFIRMED" | "NOT_ME" }) =>
      api.payments.POST("/v1/alerts/{alert_id}/respond", {
        params: { path: { alert_id: v.id } },
        body: { response: v.response },
      }),
    onSuccess: (_, v) => {
      toast(
        v.response === "NOT_ME"
          ? "Thanks — we've frozen outgoing payments and alerted our fraud team."
          : "Thanks for confirming.",
      );
      void qc.invalidateQueries({ queryKey: ["alerts"] });
      void qc.invalidateQueries({ queryKey: ["security-events"] });
    },
  });
  const freeze = useMutation({
    mutationFn: async () => data(await api.payments.POST("/v1/security/freeze")),
    onSuccess: () => {
      setFreezeOpen(false);
      toast("Outgoing payments are frozen.");
      void qc.invalidateQueries({ queryKey: ["security-events"] });
    },
  });
  const frozen = events.data?.outgoing_frozen;
  return (
    <div className="stack">
      <PageTitle title="Security centre" lead="Check unusual activity and protect your account." />
      {frozen && (
        <div className="alert danger" role="status">
          <strong>Outgoing payments are frozen.</strong> Incoming payments still arrive. Contact Aurora support to
          unfreeze.
        </div>
      )}
      <Card title="Was this you?">
        <Loadable
          query={alerts}
          isEmpty={(d) => !d.items.length}
          empty={{ title: "No alerts", body: "We'll tell you here if anything looks unusual." }}
        >
          {(d) => (
            <ul className="stack" style={{ listStyle: "none", padding: 0, margin: 0 }}>
              {d.items.map((a) => (
                <li key={a.id} className="card" style={{ boxShadow: "none" }}>
                  <div className="row" style={{ justifyContent: "space-between" }}>
                    <strong>
                      {a.subject_type === "PAYEE_ADD" ? (
                        "New payee added"
                      ) : a.subject_type === "LOGIN" ? (
                        "Sign-in from a new device"
                      ) : (
                        <>
                          Payment of <Money value={a.amount} />
                        </>
                      )}
                    </strong>
                    <StatusBadge status={a.priority} />
                  </div>
                  <div className="small muted">{formatDateTime(a.created_at)}</div>
                  <ul className="small">
                    {a.reasons.map((r) => (
                      <li key={r}>{r}</li>
                    ))}
                  </ul>
                  {a.customer_response === "NONE" ? (
                    <div className="row">
                      <button
                        type="button"
                        className="btn"
                        disabled={respond.isPending}
                        onClick={() => respond.mutate({ id: a.id, response: "CONFIRMED" })}
                      >
                        Yes, it was me
                      </button>
                      <button
                        type="button"
                        className="btn danger"
                        disabled={respond.isPending}
                        onClick={() => respond.mutate({ id: a.id, response: "NOT_ME" })}
                      >
                        No, this wasn't me
                      </button>
                    </div>
                  ) : (
                    <p className="small">
                      You answered: {a.customer_response === "NOT_ME" ? "this wasn't me" : "it was me"}.
                    </p>
                  )}
                </li>
              ))}
            </ul>
          )}
        </Loadable>
        {respond.isError && <ErrorState {...errorInfoFrom(respond.error)} />}
      </Card>
      <div className="grid grid-2">
        <Card title="Freeze outgoing payments">
          <p>
            If you think someone else can access your account or you've been tricked into paying, freeze outgoing
            payments now.
          </p>
          <button type="button" className="btn danger" disabled={Boolean(frozen)} onClick={() => setFreezeOpen(true)}>
            {frozen ? "Already frozen" : "Freeze outgoing payments"}
          </button>
        </Card>
        <Card title="Scam-safety tips">
          <ul>
            {TIPS.map((t) => (
              <li key={t}>{t}</li>
            ))}
          </ul>
        </Card>
      </div>
      <Card title="Recent security events">
        <Loadable query={events} isEmpty={(d) => !d.items.length} empty={{ title: "No recent security events" }}>
          {(d) => (
            <ul className="stack" style={{ paddingLeft: 18 }}>
              {d.items.map((e) => (
                <li key={`${e.created_at}-${e.title}`}>
                  <strong>{e.title}</strong> <span className="small muted">{formatDateTime(e.created_at)}</span>
                  <div className="small">{e.body}</div>
                </li>
              ))}
            </ul>
          )}
        </Loadable>
      </Card>
      <ConfirmDialog
        open={freezeOpen}
        title="Freeze all outgoing payments?"
        confirmLabel="Freeze now"
        tone="danger"
        busy={freeze.isPending}
        onCancel={() => setFreezeOpen(false)}
        onConfirm={() => freeze.mutate()}
      >
        <p>
          No transfers will leave your accounts until Aurora support unfreezes them after a check. Incoming payments are
          not affected.
        </p>
      </ConfirmDialog>
    </div>
  );
}
