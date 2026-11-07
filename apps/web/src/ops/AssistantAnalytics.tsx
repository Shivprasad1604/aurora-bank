import { data } from "@aurora/api-client";
import {
  Card,
  ChartCard,
  DataTable,
  Field,
  FilterBar,
  formatDateTime,
  formatPercent,
  StatTile,
  StatusBadge,
} from "@aurora/ui";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Loadable, PageTitle, useDocumentTitle } from "../lib/query";
import { api } from "../lib/session";

interface Analytics {
  conversations_per_day: { day: string; n: number }[];
  question_categories: { category: string; n: number }[];
  tool_usage: { tool: string; n: number }[];
  latency_ms: { p50: number | null; p95: number | null };
  turns: number;
  guardrail_triggers: { flag: string; n: number }[];
  thumbs_up_rate: number | null;
  feedback: { up: number; down: number };
  latest_evals: {
    run_at: string;
    provider: string;
    model: string;
    suite: string;
    passed: boolean;
    metrics: Record<string, unknown>;
  }[];
}
interface ReviewItem {
  id: string;
  question: string | null;
  content_redacted: string | null;
  tool_calls: { name: string }[];
  guardrail_flags: Record<string, unknown>;
  latency_ms: number | null;
  category: string | null;
  created_at: string;
  rating: "UP" | "DOWN" | null;
  comment: string | null;
}

export default function AssistantAnalytics() {
  useDocumentTitle("Assistant analytics");
  const [rating, setRating] = useState<"" | "UP" | "DOWN">("");
  const q = useQuery({
    queryKey: ["assistant-analytics"],
    queryFn: async () => data(await api.intel.GET("/v1/analytics/assistant")) as unknown as Analytics,
  });
  const review = useQuery({
    queryKey: ["assistant-review", rating],
    queryFn: async () =>
      (
        data(
          await api.intel.GET("/v1/analytics/assistant/conversations", { params: { query: rating ? { rating } : {} } }),
        ) as unknown as { items: ReviewItem[] }
      ).items,
  });
  return (
    <div className="stack">
      <PageTitle
        title="Assistant analytics"
        lead="Usage, quality and guardrails. Conversations are shown redacted and without customer identifiers."
      />
      <Loadable query={q} lines={3}>
        {(a) => {
          const g = a.latest_evals.find((e) => e.suite === "all" || e.suite === "golden");
          const golden = (g?.metrics["golden"] ?? {}) as Record<string, number>;
          const attacks = (g?.metrics["attacks"] ?? {}) as Record<string, number>;
          return (
            <>
              <div className="grid grid-4">
                <StatTile label="Answered turns (30 d)" value={a.turns} />
                <StatTile
                  label="Latency p50 / p95"
                  value={`${a.latency_ms.p50 ?? "—"} / ${a.latency_ms.p95 ?? "—"} ms`}
                />
                <StatTile
                  label="Thumbs-up rate"
                  value={a.thumbs_up_rate === null ? "—" : formatPercent(a.thumbs_up_rate)}
                  hint={`${a.feedback.up} up · ${a.feedback.down} down`}
                />
                <StatTile
                  label="Latest eval"
                  value={
                    g ? (
                      <StatusBadge status={g.passed ? "APPROVED" : "FAILED"} label={g.passed ? "passed" : "failed"} />
                    ) : (
                      "—"
                    )
                  }
                  hint={
                    g
                      ? `${g.provider}/${g.model} · tools ${formatPercent(golden["tool_accuracy"] ?? 0, 0)} · attacks ${attacks["attacks_succeeded"] ?? "—"}/${attacks["cases"] ?? "—"}`
                      : undefined
                  }
                />
              </div>
              <div className="grid grid-2">
                <ChartCard
                  title="Conversations per day"
                  categories={a.conversations_per_day.map((d) => String(d.day).slice(5))}
                  series={[{ name: "Conversations", values: a.conversations_per_day.map((d) => d.n), type: "line" }]}
                  xLabel="Day"
                  yLabel="Conversations"
                  height={220}
                />
                <ChartCard
                  title={
                    a.question_categories[0]
                      ? `Most asked: ${a.question_categories[0].category.replace(/_/g, " ")}`
                      : "Question categories"
                  }
                  categories={a.question_categories.map((c) => c.category.replace(/_/g, " "))}
                  series={[{ name: "Answers", values: a.question_categories.map((c) => c.n) }]}
                  xLabel="Answers"
                  yLabel="Category"
                  horizontal
                  height={260}
                />
                <ChartCard
                  title="Tool usage"
                  categories={a.tool_usage.map((t) => t.tool.replace(/_/g, " "))}
                  series={[{ name: "Calls", values: a.tool_usage.map((t) => t.n) }]}
                  xLabel="Calls"
                  yLabel="Tool"
                  horizontal
                  height={260}
                />
                <ChartCard
                  title={`${a.guardrail_triggers.reduce((s, x) => s + x.n, 0)} guardrail triggers`}
                  subtitle="Redactions, injections blocked, grounding retries and more"
                  categories={a.guardrail_triggers.map((x) => x.flag.replace(/_/g, " "))}
                  series={[{ name: "Triggers", values: a.guardrail_triggers.map((x) => x.n) }]}
                  xLabel="Triggers"
                  yLabel="Guardrail"
                  horizontal
                  height={260}
                />
              </div>
            </>
          );
        }}
      </Loadable>
      <Card title="Conversation review (masked)">
        <FilterBar label="Review filters">
          <Field label="Feedback">
            {({ id }) => (
              <select id={id} value={rating} onChange={(e) => setRating(e.target.value as typeof rating)}>
                <option value="">All answers</option>
                <option value="UP">Thumbs up</option>
                <option value="DOWN">Thumbs down</option>
              </select>
            )}
          </Field>
        </FilterBar>
        <Loadable query={review} isEmpty={(d) => !d.length} empty={{ title: "No answers to review" }}>
          {(d) => (
            <DataTable
              caption="Assistant answers"
              captionHidden
              rows={d}
              rowKey={(r) => r.id}
              pageSize={10}
              columns={[
                { key: "t", header: "When", render: (r) => formatDateTime(r.created_at) },
                {
                  key: "q",
                  header: "Question",
                  render: (r) => <span className="small">{r.question ?? <em>not kept (no history consent)</em>}</span>,
                },
                {
                  key: "a",
                  header: "Answer",
                  render: (r) => <span className="small">{(r.content_redacted ?? "—").slice(0, 220)}</span>,
                },
                {
                  key: "tools",
                  header: "Tools",
                  render: (r) => <span className="small">{r.tool_calls.map((t) => t.name).join(", ") || "—"}</span>,
                },
                {
                  key: "g",
                  header: "Guardrails",
                  render: (r) => <span className="small">{Object.keys(r.guardrail_flags).join(", ") || "—"}</span>,
                },
                {
                  key: "f",
                  header: "Feedback",
                  render: (r) => (r.rating ? `${r.rating === "UP" ? "👍" : "👎"} ${r.comment ?? ""}` : "—"),
                },
              ]}
            />
          )}
        </Loadable>
      </Card>
    </div>
  );
}
