import { data, errorInfoFrom, idempotencyKey, type RiskSchemas } from "@aurora/api-client";
import {
  Card,
  ConfirmDialog,
  DataTable,
  ErrorState,
  Field,
  formatDateTime,
  formatPercent,
  StatusBadge,
  Tabs,
  useToast,
} from "@aurora/ui";
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { Loadable, PageTitle, useDocumentTitle } from "../lib/query";
import { api, useMe } from "../lib/session";

type Rule = RiskSchemas["schemas"]["Rule"];
type Backtest = RiskSchemas["schemas"]["Backtest"];

/** Shape check for the rules DSL; the risk engine validates fully on save. */
const condition: z.ZodType<unknown> = z.lazy(() =>
  z.union([
    z.object({ all: z.array(condition).min(1) }).strict(),
    z.object({ any: z.array(condition).min(1) }).strict(),
    z.object({ not: condition }).strict(),
    z
      .object({
        feature: z.string().min(1),
        op: z.enum(["==", "!=", ">", ">=", "<", "<=", "in", "not_in"]),
        value: z.union([z.number(), z.string(), z.boolean(), z.array(z.union([z.number(), z.string()]))]),
      })
      .strict(),
  ]),
);

const draftSchema = z.object({
  rule_key: z.string().regex(/^R\d{3}$/, "Use R followed by three digits, e.g. R013"),
  name: z.string().min(3).max(80),
  description: z.string().max(500).optional(),
  score_weight: z.coerce.number().int().min(0).max(1000),
  floor_band: z.enum(["", "STEP_UP", "HOLD", "BLOCK"]),
  condition_json: z.string().superRefine((v, ctx) => {
    try {
      const parsed = condition.safeParse(JSON.parse(v));
      if (!parsed.success)
        ctx.addIssue({ code: "custom", message: "Not a valid rule condition (all/any/not or feature/op/value)" });
    } catch {
      ctx.addIssue({ code: "custom", message: "Condition must be valid JSON" });
    }
  }),
});
type Draft = z.output<typeof draftSchema>;
// score_weight is typed text coerced to a number, so the form's input and output types differ.
type DraftInput = z.input<typeof draftSchema>;

function RuleEditor(props: { onCreated: (r: Rule) => void }) {
  const form = useForm<DraftInput, unknown, Draft>({
    resolver: zodResolver(draftSchema),
    defaultValues: {
      rule_key: "R013",
      name: "",
      score_weight: 150,
      floor_band: "",
      condition_json: JSON.stringify(
        {
          all: [
            { feature: "amount_minor", op: ">=", value: 5000000 },
            { feature: "payee_age_hours", op: "<", value: 24 },
          ],
        },
        null,
        2,
      ),
    },
  });
  const save = useMutation({
    mutationFn: async (v: Draft) =>
      data(
        await api.risk.POST("/v1/rules", {
          params: { header: { "Idempotency-Key": idempotencyKey() } },
          body: {
            rule_key: v.rule_key,
            name: v.name,
            description: v.description ?? "",
            condition: JSON.parse(v.condition_json) as Record<string, never>,
            score_weight: v.score_weight,
            is_hard_floor: v.floor_band !== "",
            floor_band: v.floor_band === "" ? null : v.floor_band,
          },
        }),
      ),
    onSuccess: props.onCreated,
  });
  const e = form.formState.errors;
  return (
    <form className="stack" noValidate onSubmit={form.handleSubmit((v) => save.mutate(v))}>
      <div className="grid grid-3">
        <Field label="Rule key" error={e.rule_key?.message}>
          {({ id, invalid }) => <input id={id} aria-invalid={invalid} {...form.register("rule_key")} />}
        </Field>
        <Field label="Name" error={e.name?.message}>
          {({ id, invalid }) => <input id={id} aria-invalid={invalid} {...form.register("name")} />}
        </Field>
        <Field label="Score weight (0–1000)" error={e.score_weight?.message}>
          {({ id, invalid }) => (
            <input id={id} type="number" aria-invalid={invalid} {...form.register("score_weight")} />
          )}
        </Field>
        <Field label="Minimum band (hard floor)">
          {({ id }) => (
            <select id={id} {...form.register("floor_band")}>
              <option value="">None</option>
              <option value="STEP_UP">Step-up</option>
              <option value="HOLD">Hold</option>
              <option value="BLOCK">Block</option>
            </select>
          )}
        </Field>
        <Field label="Description">{({ id }) => <input id={id} {...form.register("description")} />}</Field>
      </div>
      <Field
        label="Condition (rules DSL, JSON)"
        hint='Combine {"all": […]}, {"any": […]}, {"not": …} and {"feature", "op", "value"} leaves.'
        error={e.condition_json?.message}
      >
        {({ id, describedBy, invalid }) => (
          <textarea
            id={id}
            rows={8}
            spellCheck={false}
            style={{ fontFamily: "monospace" }}
            aria-invalid={invalid}
            aria-describedby={describedBy}
            {...form.register("condition_json")}
          />
        )}
      </Field>
      {save.isError && <ErrorState {...errorInfoFrom(save.error)} />}
      <div>
        <button type="submit" className="btn" disabled={save.isPending}>
          Save draft
        </button>
      </div>
    </form>
  );
}

function Rules() {
  const qc = useQueryClient();
  const toast = useToast();
  const rules = useQuery({ queryKey: ["rules"], queryFn: async () => data(await api.risk.GET("/v1/rules")) });
  const rulesets = useQuery({ queryKey: ["rulesets"], queryFn: async () => data(await api.risk.GET("/v1/rulesets")) });
  const [backtests, setBacktests] = useState<Record<string, Backtest>>({});
  const [rollback, setRollback] = useState(false);
  const backtest = useMutation({
    mutationFn: async (id: string) =>
      data(await api.risk.POST("/v1/rules/{rule_id}/backtest", { params: { path: { rule_id: id } } })),
    onSuccess: (b) => setBacktests((x) => ({ ...x, [b.rule_id]: b })),
  });
  const submit = useMutation({
    mutationFn: async (id: string) =>
      data(await api.risk.POST("/v1/rules/{rule_id}/submit", { params: { path: { rule_id: id } } })),
    onSuccess: () => {
      toast("Submitted for supervisor approval.");
      void qc.invalidateQueries({ queryKey: ["rules"] });
      void qc.invalidateQueries({ queryKey: ["risk-approvals"] });
    },
  });
  const doRollback = useMutation({
    mutationFn: async () =>
      api.risk.POST("/v1/rulesets/rollback", { params: { header: { "Idempotency-Key": idempotencyKey() } } }),
    onSuccess: () => {
      setRollback(false);
      toast("Rollback requested; a different supervisor must approve it.");
      void qc.invalidateQueries({ queryKey: ["risk-approvals"] });
    },
  });
  return (
    <div className="stack">
      <Card title="Draft a rule">
        <RuleEditor
          onCreated={() => {
            toast("Draft saved. Backtest it before submitting.");
            void qc.invalidateQueries({ queryKey: ["rules"] });
          }}
        />
      </Card>
      <Card title="Rules">
        {(backtest.isError || submit.isError) && <ErrorState {...errorInfoFrom(backtest.error ?? submit.error)} />}
        <Loadable query={rules}>
          {(d) => (
            <DataTable
              caption="Rules and versions"
              captionHidden
              rows={d.items}
              rowKey={(r) => r.id}
              pageSize={15}
              columns={[
                {
                  key: "k",
                  header: "Rule",
                  render: (r) => `${r.rule_key} v${r.version}`,
                  sortValue: (r) => `${r.rule_key}-${String(r.version).padStart(3, "0")}`,
                },
                { key: "n", header: "Name", render: (r) => r.name },
                { key: "s", header: "Status", render: (r) => <StatusBadge status={r.status} /> },
                { key: "w", header: "Weight", numeric: true, render: (r) => r.score_weight ?? 0 },
                {
                  key: "bt",
                  header: "Backtest (30 days)",
                  render: (r) => {
                    const b = backtests[r.id];
                    return b ? (
                      <span className="small">
                        alerts {b.alerts_before} → {b.alerts_after}; +{b.added_tp ?? 0} TP / +{b.added_fp ?? 0} FP
                      </span>
                    ) : r.backtest_id ? (
                      <span className="small muted">done</span>
                    ) : (
                      "—"
                    );
                  },
                },
                {
                  key: "a",
                  header: "Actions",
                  render: (r) =>
                    r.status === "DRAFT" ? (
                      <div className="row">
                        <button
                          type="button"
                          className="btn secondary small"
                          onClick={() => backtest.mutate(r.id)}
                          disabled={backtest.isPending}
                        >
                          Backtest<span className="sr-only"> {r.rule_key}</span>
                        </button>
                        <button
                          type="button"
                          className="btn small"
                          onClick={() => submit.mutate(r.id)}
                          disabled={!(backtests[r.id] || r.backtest_id) || submit.isPending}
                        >
                          Submit<span className="sr-only"> {r.rule_key}</span>
                        </button>
                      </div>
                    ) : null,
                },
              ]}
            />
          )}
        </Loadable>
      </Card>
      <Card
        title="Ruleset history"
        action={
          <button type="button" className="btn secondary" onClick={() => setRollback(true)}>
            Request rollback
          </button>
        }
      >
        <Loadable query={rulesets}>
          {(d) => (
            <DataTable
              caption="Ruleset versions"
              captionHidden
              rows={d.items}
              rowKey={(r) => String(r.version)}
              columns={[
                { key: "v", header: "Version", numeric: true, render: (r) => r.version },
                {
                  key: "s",
                  header: "Status",
                  render: (r) => (
                    <StatusBadge status={r.active ? "ACTIVE" : "RETIRED"} label={r.active ? "active" : "superseded"} />
                  ),
                },
                { key: "rules", header: "Rules", numeric: true, render: (r) => r.rule_ids.length },
                { key: "by", header: "Activated by", render: (r) => r.activated_by ?? "—" },
                {
                  key: "at",
                  header: "Activated",
                  render: (r) => (r.activated_at ? formatDateTime(r.activated_at) : "—"),
                },
              ]}
            />
          )}
        </Loadable>
      </Card>
      <ConfirmDialog
        open={rollback}
        title="Roll back to the previous ruleset?"
        confirmLabel="Request rollback"
        busy={doRollback.isPending}
        onCancel={() => setRollback(false)}
        onConfirm={() => doRollback.mutate()}
      >
        <p>The rollback takes effect only after a different supervisor approves it.</p>
      </ConfirmDialog>
    </div>
  );
}

function Approvals() {
  const qc = useQueryClient();
  const toast = useToast();
  const me = useMe();
  const supervisor = me.data?.roles.includes("FRAUD_SUPERVISOR") ?? false;
  const risk = useQuery({
    queryKey: ["risk-approvals"],
    queryFn: async () => data(await api.risk.GET("/v1/approvals", { params: { query: { status: "PENDING" } } })),
  });
  const cases = useQuery({
    enabled: supervisor,
    queryKey: ["case-approvals"],
    queryFn: async () =>
      data(await api.payments.GET("/v1/ops/approvals", { params: { query: { status: "PENDING" } } })),
  });
  const decide = useMutation({
    mutationFn: async (v: { source: "risk" | "case"; id: string; approve: boolean }) => {
      if (v.source === "risk") {
        const path = v.approve ? "/v1/approvals/{approval_id}/approve" : "/v1/approvals/{approval_id}/reject";
        return api.risk.POST(path, { params: { path: { approval_id: v.id } }, body: {} });
      }
      const path = v.approve ? "/v1/ops/approvals/{approval_id}/approve" : "/v1/ops/approvals/{approval_id}/reject";
      return api.payments.POST(path, { params: { path: { approval_id: v.id } } });
    },
    onSuccess: (_, v) => {
      toast(v.approve ? "Approved." : "Rejected.");
      void qc.invalidateQueries({ queryKey: ["risk-approvals"] });
      void qc.invalidateQueries({ queryKey: ["case-approvals"] });
      void qc.invalidateQueries({ queryKey: ["rules"] });
      void qc.invalidateQueries({ queryKey: ["models"] });
    },
  });
  const rows = [
    ...(risk.data?.items ?? []).map((a) => ({ ...a, source: "risk" as const })),
    ...(cases.data?.items ?? []).map((a) => ({ ...a, source: "case" as const })),
  ];
  return (
    <Card title="Approvals inbox">
      {!supervisor && <p className="muted">Only supervisors can decide. You can see requests here.</p>}
      {decide.isError && <ErrorState {...errorInfoFrom(decide.error)} />}
      <Loadable query={risk} isEmpty={() => rows.length === 0} empty={{ title: "Nothing waiting for approval" }}>
        {() => (
          <DataTable
            caption="Pending approvals"
            captionHidden
            rows={rows}
            rowKey={(a) => a.id}
            columns={[
              {
                key: "k",
                header: "Request",
                render: (a) => (
                  <>
                    <strong>{a.kind.replace(/_/g, " ").toLowerCase()}</strong>{" "}
                    <span className="small muted">({a.source === "risk" ? "risk engine" : "fraud case"})</span>
                    {"summary" in a && a.summary && <div className="small">{a.summary}</div>}
                  </>
                ),
              },
              { key: "m", header: "Maker", render: (a) => a.maker_id },
              {
                key: "d",
                header: "Change",
                render: (a) => (
                  <details>
                    <summary>View diff</summary>
                    <pre className="small" style={{ whiteSpace: "pre-wrap", maxWidth: 480 }}>
                      {JSON.stringify(a.payload ?? {}, null, 2)}
                    </pre>
                  </details>
                ),
              },
              {
                key: "a",
                header: "Decision",
                render: (a) =>
                  supervisor ? (
                    <div className="row">
                      <button
                        type="button"
                        className="btn small"
                        disabled={decide.isPending}
                        onClick={() => decide.mutate({ source: a.source, id: a.id, approve: true })}
                      >
                        Approve
                      </button>
                      <button
                        type="button"
                        className="btn secondary small"
                        disabled={decide.isPending}
                        onClick={() => decide.mutate({ source: a.source, id: a.id, approve: false })}
                      >
                        Reject
                      </button>
                    </div>
                  ) : (
                    <StatusBadge status={a.status} />
                  ),
              },
            ]}
          />
        )}
      </Loadable>
      <p className="small muted">Maker-checker: the person who requested a change cannot approve it.</p>
    </Card>
  );
}

function Models() {
  const qc = useQueryClient();
  const toast = useToast();
  const q = useQuery({ queryKey: ["models"], queryFn: async () => data(await api.risk.GET("/v1/models")) });
  const promote = useMutation({
    mutationFn: async (v: string) =>
      api.risk.POST("/v1/models/{version}/promote", {
        params: { path: { version: v }, header: { "Idempotency-Key": idempotencyKey() } },
      }),
    onSuccess: () => {
      toast("Promotion requested; a supervisor must approve it.");
      void qc.invalidateQueries({ queryKey: ["risk-approvals"] });
    },
  });
  return (
    <Card title="Champion vs challenger">
      {promote.isError && <ErrorState {...errorInfoFrom(promote.error)} />}
      <Loadable query={q}>
        {(m) => (
          <div className="stack">
            <table className="data">
              <caption className="sr-only">Model comparison</caption>
              <thead>
                <tr>
                  <th scope="col">Metric</th>
                  <th scope="col" className="num">
                    Champion ({m.loaded.champion ?? "—"})
                  </th>
                  <th scope="col" className="num">
                    Challenger ({m.loaded.challenger ?? "none"})
                  </th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <th scope="row">PR-AUC on labelled shadow traffic</th>
                  <td className="num">{m.report.champion_pr_auc?.toFixed(3) ?? "—"}</td>
                  <td className="num">{m.report.challenger_pr_auc?.toFixed(3) ?? "—"}</td>
                </tr>
                <tr>
                  <th scope="row">Alert rate (score ≥ 600)</th>
                  <td className="num">
                    {m.report.champion_alert_rate !== undefined ? formatPercent(m.report.champion_alert_rate) : "—"}
                  </td>
                  <td className="num">
                    {m.report.challenger_alert_rate !== undefined ? formatPercent(m.report.challenger_alert_rate) : "—"}
                  </td>
                </tr>
                <tr>
                  <th scope="row">Shadow scores</th>
                  <td className="num" colSpan={2}>
                    {m.report.shadow_scores} (minimum {m.report.min_shadow_scores_for_promotion} to promote)
                  </td>
                </tr>
              </tbody>
            </table>
            {m.loaded.challenger && (
              <div>
                <button
                  type="button"
                  className="btn"
                  disabled={m.report.shadow_scores < m.report.min_shadow_scores_for_promotion || promote.isPending}
                  onClick={() => promote.mutate(m.loaded.challenger!)}
                >
                  Request promotion of {m.loaded.challenger}
                </button>
              </div>
            )}
            <DataTable
              caption="Deployments"
              rows={m.deployments}
              rowKey={(d) => d.id}
              columns={[
                { key: "v", header: "Version", render: (d) => d.model_version },
                { key: "r", header: "Role", render: (d) => d.role.toLowerCase() },
                { key: "s", header: "Status", render: (d) => <StatusBadge status={d.status} /> },
                {
                  key: "t",
                  header: "Activated",
                  render: (d) => (d.activated_at ? formatDateTime(d.activated_at) : "—"),
                },
              ]}
            />
          </div>
        )}
      </Loadable>
    </Card>
  );
}

export default function RulesModels() {
  useDocumentTitle("Rules & models");
  return (
    <div className="stack">
      <PageTitle title="Rules & models" lead="Draft → backtest → approve. Every change needs a second person." />
      <Tabs
        label="Rules and models"
        tabs={[
          { id: "rules", label: "Rules", content: <Rules /> },
          { id: "approvals", label: "Approvals", content: <Approvals /> },
          { id: "models", label: "Models", content: <Models /> },
        ]}
      />
    </div>
  );
}
