import { data, errorInfoFrom } from "@aurora/api-client";
import { Card, DataTable, ErrorState, Field, FilterBar, formatDateTime, StatusBadge } from "@aurora/ui";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Loadable, PageTitle, useDocumentTitle } from "../lib/query";
import { api, useMe } from "../lib/session";

export default function AuditLog() {
  useDocumentTitle("Audit log");
  const me = useMe();
  const [entityType, setEntityType] = useState("");
  const [entityId, setEntityId] = useState("");
  const [actor, setActor] = useState("");
  const query = {
    limit: 200,
    ...(entityType ? { entity_type: entityType } : {}),
    ...(entityId ? { entity_id: entityId } : {}),
    ...(actor ? { actor_id: actor } : {}),
  };
  const q = useQuery({
    queryKey: ["audit", query],
    queryFn: async () => data(await api.payments.GET("/v1/ops/audit", { params: { query } })),
  });
  const verify = useMutation({ mutationFn: async () => data(await api.payments.POST("/v1/ops/audit/verify")) });
  const canExport = me.data?.roles.includes("COMPLIANCE_OFFICER");
  const csv = `/api/ops/audit/export.csv?${new URLSearchParams(
    Object.entries(query)
      .filter(([k]) => k !== "limit")
      .map(([k, v]) => [k, String(v)]),
  ).toString()}`;
  const v = verify.data as Record<string, unknown> | undefined;
  return (
    <div className="stack">
      <PageTitle
        title="Audit log"
        lead="Append-only, hash-chained record of every state change."
        action={
          <div className="row">
            <button type="button" className="btn secondary" onClick={() => verify.mutate()} disabled={verify.isPending}>
              {verify.isPending ? "Verifying…" : "Verify chain"}
            </button>
            {canExport && (
              <a className="btn secondary" href={csv} download>
                Export CSV
              </a>
            )}
          </div>
        }
      />
      <div aria-live="polite">
        {v && (
          <div className={`alert ${v["valid"] ? "success" : "danger"}`}>
            <strong>
              {v["valid"] ? "Chain verified: no tampering found." : "Chain broken — investigate immediately."}
            </strong>{" "}
            {String(v["checked"] ?? "")} events checked
            {v["broken_at"] ? `; first break at #${String(v["broken_at"])}` : ""}.
          </div>
        )}
        {verify.isError && <ErrorState {...errorInfoFrom(verify.error)} />}
      </div>
      <Card>
        <FilterBar label="Audit filters">
          <Field label="Entity type">
            {({ id }) => (
              <input
                id={id}
                value={entityType}
                onChange={(e) => setEntityType(e.target.value)}
                placeholder="CASE, TRANSFER, PAYEE…"
              />
            )}
          </Field>
          <Field label="Entity id">
            {({ id }) => <input id={id} value={entityId} onChange={(e) => setEntityId(e.target.value)} />}
          </Field>
          <Field label="Actor id">
            {({ id }) => <input id={id} value={actor} onChange={(e) => setActor(e.target.value)} />}
          </Field>
        </FilterBar>
        <Loadable query={q} isEmpty={(d) => !d.items.length} empty={{ title: "No audit events match" }}>
          {(d) => (
            <DataTable
              caption={`${d.items.length} audit events`}
              rows={d.items}
              rowKey={(e) => e.id}
              pageSize={20}
              columns={[
                { key: "seq", header: "#", numeric: true, render: (e) => e.seq, sortValue: (e) => e.seq },
                { key: "t", header: "When", render: (e) => formatDateTime(e.occurred_at) },
                { key: "a", header: "Action", render: (e) => <code className="small">{e.action}</code> },
                {
                  key: "e",
                  header: "Entity",
                  render: (e) => `${e.entity_type} ${e.entity_id ? e.entity_id.slice(0, 13) : ""}`,
                },
                {
                  key: "who",
                  header: "Actor",
                  render: (e) => (
                    <>
                      <StatusBadge status={e.actor_type} tone="neutral" />{" "}
                      <span className="small">{e.actor_id ?? ""}</span>
                    </>
                  ),
                },
                { key: "r", header: "Reason", render: (e) => <span className="small">{e.reason ?? "—"}</span> },
                {
                  key: "h",
                  header: "Hash",
                  render: (e) => <code className="small">{(e.hash ?? "").slice(0, 10)}…</code>,
                },
              ]}
            />
          )}
        </Loadable>
      </Card>
    </div>
  );
}
