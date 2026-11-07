import { data, errorInfoFrom } from "@aurora/api-client";
import {
  Card,
  DataTable,
  ErrorState,
  Field,
  FilterBar,
  formatDateTime,
  Money,
  StatusBadge,
  useToast,
} from "@aurora/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { Loadable, PageTitle, useDocumentTitle } from "../lib/query";
import { api } from "../lib/session";

function age(iso: string): string {
  const m = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000));
  return m < 60 ? `${m} min` : m < 1440 ? `${Math.round(m / 60)} h` : `${Math.round(m / 1440)} d`;
}

export default function AlertQueue() {
  useDocumentTitle("Alert queue");
  const navigate = useNavigate();
  const qc = useQueryClient();
  const toast = useToast();
  const [priority, setPriority] = useState<"" | "CRITICAL" | "HIGH" | "MEDIUM">("");
  const q = useQuery({
    queryKey: ["queue", priority],
    queryFn: async () =>
      data(await api.payments.GET("/v1/ops/alerts", { params: { query: priority ? { priority } : {} } })),
    refetchInterval: 20_000,
  });
  const assign = useMutation({
    mutationFn: async (id: string) =>
      data(
        await api.payments.POST("/v1/ops/alerts/{alert_id}/assign", { params: { path: { alert_id: id } }, body: {} }),
      ),
    onSuccess: (r) => {
      toast("Assigned to you.");
      void qc.invalidateQueries({ queryKey: ["queue"] });
      const caseId = (r as { case_id?: string }).case_id;
      if (caseId) navigate(`/ops/cases/${caseId}`);
    },
  });
  return (
    <div className="stack">
      <PageTitle title="Alerts & cases" lead="Your queue, ordered by priority and SLA." />
      <Card>
        <FilterBar label="Queue filters">
          <Field label="Priority">
            {({ id }) => (
              <select id={id} value={priority} onChange={(e) => setPriority(e.target.value as typeof priority)}>
                <option value="">All</option>
                <option value="CRITICAL">Critical</option>
                <option value="HIGH">High</option>
                <option value="MEDIUM">Medium</option>
              </select>
            )}
          </Field>
        </FilterBar>
        {assign.isError && <ErrorState {...errorInfoFrom(assign.error)} />}
        <Loadable
          query={q}
          isEmpty={(d) => !d.items.length}
          empty={{ title: "Queue is clear", body: "No open alerts in your queues." }}
        >
          {(d) => (
            <DataTable
              caption={`${d.items.length} open alerts`}
              rows={d.items}
              rowKey={(a) => a.id}
              pageSize={20}
              onRowClick={(a) => navigate(`/ops/cases/${a.case_id}`)}
              columns={[
                {
                  key: "p",
                  header: "Priority",
                  render: (a) => <StatusBadge status={a.priority} />,
                  sortValue: (a) => ["MEDIUM", "HIGH", "CRITICAL"].indexOf(a.priority),
                },
                {
                  key: "sla",
                  header: "SLA",
                  render: (a) => (
                    <StatusBadge
                      status={a.sla_state}
                      tone={a.sla_state === "BREACHED" ? "danger" : a.sla_state === "AMBER" ? "warning" : "success"}
                      label={a.sla_state.toLowerCase()}
                    />
                  ),
                  sortValue: (a) => ["GREEN", "AMBER", "BREACHED"].indexOf(a.sla_state),
                },
                { key: "c", header: "Customer", render: (a) => a.customer_masked ?? "—" },
                {
                  key: "amt",
                  header: "Amount",
                  numeric: true,
                  render: (a) => <Money value={a.amount} />,
                  sortValue: (a) => a.amount.amount_minor,
                },
                { key: "r", header: "Reasons", render: (a) => <span className="small">{a.reasons.join("; ")}</span> },
                {
                  key: "age",
                  header: "Age",
                  render: (a) => <span title={formatDateTime(a.created_at)}>{age(a.created_at)}</span>,
                  sortValue: (a) => a.created_at,
                },
                { key: "s", header: "Status", render: (a) => <StatusBadge status={a.status} /> },
                {
                  key: "act",
                  header: "Action",
                  render: (a) =>
                    a.assigned_to ? (
                      <span className="small muted">assigned</span>
                    ) : (
                      <button
                        type="button"
                        className="btn secondary small"
                        onClick={(e) => {
                          e.stopPropagation();
                          assign.mutate(a.id);
                        }}
                      >
                        Assign to me
                      </button>
                    ),
                },
              ]}
            />
          )}
        </Loadable>
      </Card>
    </div>
  );
}
