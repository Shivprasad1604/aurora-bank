import { data, errorInfoFrom } from "@aurora/api-client";
import { Card, DataTable, ErrorState, formatDateTime, useToast } from "@aurora/ui";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Loadable, PageTitle, useDocumentTitle } from "../lib/query";
import { api, useAnalytics } from "../lib/session";
import { useConsents } from "./Layout";

const PURPOSES: Record<string, { title: string; body: string }> = {
  ANALYTICS: {
    title: "App usage analytics",
    body: "Which pages and buttons you use, under a pseudonymous id. Never your name, account numbers or what you type. Turning it off stops collection within a minute and deletes stored events within 24 hours.",
  },
  PERSONALISATION: {
    title: "Personalised recommendations",
    body: "Use your transactions and profile to suggest products with reasons. Without it you see a general, non-personalised list.",
  },
  ASSISTANT_HISTORY: {
    title: "Assistant history",
    body: "Keep your assistant conversations for 90 days so you can read them later. Without it, only anonymous quality data is kept.",
  },
};

export default function Privacy() {
  useDocumentTitle("Privacy & consent");
  const q = useConsents();
  const qc = useQueryClient();
  const toast = useToast();
  const { setConsent } = useAnalytics();
  const save = useMutation({
    mutationFn: async (v: { purpose: "ANALYTICS" | "PERSONALISATION" | "ASSISTANT_HISTORY"; granted: boolean }) =>
      data(await api.intel.PUT("/v1/consents", { body: { notice_version: q.data!.notice_version, purposes: [v] } })),
    onSuccess: (d, v) => {
      qc.setQueryData(["consents"], d);
      if (v.purpose === "ANALYTICS") setConsent(v.granted);
      void qc.invalidateQueries({ queryKey: ["recos"] });
      toast("Your choice has been saved.");
    },
  });
  const exportData = useMutation({
    mutationFn: async () => data(await api.intel.POST("/v1/privacy/export")),
    onSuccess: (d) => {
      const url = URL.createObjectURL(new Blob([JSON.stringify(d, null, 2)], { type: "application/json" }));
      const a = document.createElement("a");
      a.href = url;
      a.download = "aurora-my-data.json";
      a.click();
      URL.revokeObjectURL(url);
    },
  });
  return (
    <div className="stack">
      <PageTitle title="Privacy & consent" lead="You decide how Aurora may use your data. Change it any time." />
      <Loadable query={q}>
        {(d) => (
          <>
            <Card title="Your choices">
              <div className="stack">
                {d.purposes.map((p) => {
                  const info = PURPOSES[p.purpose]!;
                  const id = `consent-${p.purpose}`;
                  return (
                    <div
                      key={p.purpose}
                      className="row"
                      style={{ alignItems: "flex-start", justifyContent: "space-between" }}
                    >
                      <div style={{ maxWidth: 640 }}>
                        <label htmlFor={id}>
                          <strong>{info.title}</strong>
                        </label>
                        <p className="small muted" id={`${id}-desc`} style={{ margin: 0 }}>
                          {info.body}
                        </p>
                      </div>
                      <input
                        id={id}
                        type="checkbox"
                        role="switch"
                        aria-describedby={`${id}-desc`}
                        checked={p.granted}
                        disabled={save.isPending}
                        onChange={(e) => save.mutate({ purpose: p.purpose, granted: e.target.checked })}
                        style={{ width: 24, height: 24 }}
                      />
                    </div>
                  );
                })}
              </div>
              {save.isError && <ErrorState {...errorInfoFrom(save.error)} />}
              <p className="small muted">Privacy notice version {d.notice_version}.</p>
            </Card>
            <Card title="History">
              <DataTable
                caption="Consent history"
                captionHidden
                rows={d.history.map(
                  (h, i) => ({ ...(h as Record<string, unknown>), _i: i }) as Record<string, unknown> & { _i: number },
                )}
                rowKey={(h) => String(h._i)}
                empty={<p className="muted">No changes yet.</p>}
                columns={[
                  { key: "p", header: "Purpose", render: (h) => String(h["purpose"]) },
                  { key: "g", header: "Choice", render: (h) => (h["granted"] ? "Allowed" : "Not allowed") },
                  { key: "t", header: "When", render: (h) => formatDateTime(String(h["granted_at"])) },
                ]}
              />
            </Card>
          </>
        )}
      </Loadable>
      <Card title="Download my data">
        <p>
          Get a copy of what Aurora's intelligence service holds about you: consents, profile, recommendations,
          applications and feedback.
        </p>
        <button
          type="button"
          className="btn secondary"
          onClick={() => exportData.mutate()}
          disabled={exportData.isPending}
        >
          {exportData.isPending ? "Preparing…" : "Download my data (JSON)"}
        </button>
        {exportData.isError && <ErrorState {...errorInfoFrom(exportData.error)} />}
      </Card>
    </div>
  );
}
