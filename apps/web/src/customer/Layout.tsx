import { data } from "@aurora/api-client";
import {
  AppShell,
  Avatar,
  BrandMark,
  ChatPanel,
  ConsentBanner,
  formatDateTime,
  Icon,
  type IconName,
  Skeleton,
} from "@aurora/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useContext, useEffect, useRef, useState } from "react";
import { Link, NavLink, Outlet, useNavigate } from "react-router-dom";
import { api, loginUrl, logout, useAnalytics, useMe, usePageViews } from "../lib/session";
import { SUGGESTIONS, useAssistant } from "./assistant";

const NAV: { to: string; label: string; icon: IconName; end?: boolean }[] = [
  { to: "/app", label: "Home", icon: "home", end: true },
  { to: "/app/transactions", label: "Transactions", icon: "list" },
  { to: "/app/payees", label: "Payees", icon: "users" },
  { to: "/app/transfer", label: "Transfer", icon: "transfer" },
  { to: "/app/security", label: "Security centre", icon: "shield" },
  { to: "/app/products", label: "Products", icon: "grid" },
  { to: "/app/assistant", label: "Assistant", icon: "sparkle" },
  { to: "/app/privacy", label: "Privacy & consent", icon: "lock" },
];

type AssistantState = ReturnType<typeof useAssistant>;
const AssistantCtx = createContext<AssistantState | null>(null);
export function useSharedAssistant(): AssistantState {
  const v = useContext(AssistantCtx);
  if (!v) throw new Error("assistant context missing");
  return v;
}

export function useConsents() {
  return useQuery({ queryKey: ["consents"], queryFn: async () => data(await api.intel.GET("/v1/consents")) });
}

function Notifications() {
  const [open, setOpen] = useState(false);
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["notifications"],
    queryFn: async () => data(await api.payments.GET("/v1/notifications")),
    refetchInterval: 60_000,
  });
  const read = useMutation({
    mutationFn: async (id: string) =>
      api.payments.POST("/v1/notifications/{notification_id}/read", { params: { path: { notification_id: id } } }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["notifications"] }),
  });
  const items = q.data?.items ?? [];
  const unread = items.filter((n) => !n.read_at).length;
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => {
      if (!ref.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [open]);
  return (
    <div ref={ref} style={{ position: "relative" }}>
      <button
        type="button"
        className="btn ghost"
        aria-expanded={open}
        aria-haspopup="true"
        onClick={() => setOpen(!open)}
        onKeyDown={(e) => e.key === "Escape" && setOpen(false)}
      >
        Notifications
        {unread > 0 && (
          <span className="badge warning" style={{ marginLeft: 6 }}>
            {unread} new
          </span>
        )}
      </button>
      {open && (
        <div
          className="card"
          role="region"
          aria-label="Notifications"
          style={{
            position: "absolute",
            right: 0,
            top: "110%",
            width: 360,
            maxHeight: 420,
            overflowY: "auto",
            zIndex: 20,
            color: "var(--slate-900)",
          }}
        >
          {items.length === 0 && <p className="muted">You're all caught up.</p>}
          <ul style={{ listStyle: "none", margin: 0, padding: 0 }} className="stack">
            {items.slice(0, 15).map((n) => (
              <li key={n.id}>
                <strong>{n.title}</strong>
                {!n.read_at && (
                  <button
                    type="button"
                    className="btn ghost small"
                    onClick={() => read.mutate(n.id)}
                    style={{ color: "var(--color-primary)" }}
                  >
                    Mark read
                  </button>
                )}
                <div className="small">{n.body}</div>
                <div className="small muted">{formatDateTime(n.created_at)}</div>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

function DevOtpInbox() {
  const q = useQuery({
    queryKey: ["dev-otp"],
    queryFn: async () => data(await api.payments.GET("/v1/dev/otp-inbox")),
    refetchInterval: 3000,
  });
  if (!q.data?.items.length) return null;
  return (
    <aside
      className="card small"
      aria-label="Development OTP inbox"
      style={{ position: "fixed", left: 16, bottom: 16, zIndex: 25, maxWidth: 260 }}
    >
      <strong>Dev OTP inbox</strong> <span className="muted">(dev only)</span>
      <ul style={{ margin: "6px 0 0", paddingLeft: 16 }}>
        {q.data.items.map((o) => (
          <li key={`${o.at}-${o.code}`}>
            {o.purpose}: <code data-testid="dev-otp">{o.code}</code>
          </li>
        ))}
      </ul>
    </aside>
  );
}

function ConsentPrompt() {
  const consents = useConsents();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const { setConsent } = useAnalytics();
  const [hidden, setHidden] = useState(() => sessionStorage.getItem("consent_prompt_seen") === "1");
  const granted = (p: string) => consents.data?.purposes.find((x) => x.purpose === p)?.granted ?? false;
  useEffect(() => {
    if (consents.data) setConsent(granted("ANALYTICS"));
  });
  const save = useMutation({
    mutationFn: async (grant: boolean) =>
      api.intel.PUT("/v1/consents", {
        body: {
          notice_version: consents.data!.notice_version,
          purposes: [
            { purpose: "ANALYTICS", granted: grant },
            { purpose: "PERSONALISATION", granted: grant },
          ],
        },
      }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["consents"] }),
  });
  if (hidden || !consents.data || consents.data.history.length > 0) return null;
  const done = (grant: boolean | null) => {
    sessionStorage.setItem("consent_prompt_seen", "1");
    setHidden(true);
    if (grant !== null) save.mutate(grant);
  };
  return (
    <ConsentBanner
      onAccept={() => done(true)}
      onDecline={() => done(false)}
      onManage={() => {
        done(null);
        navigate("/app/privacy");
      }}
    />
  );
}

export function CustomerLayout() {
  const me = useMe();
  usePageViews();
  const assistant = useAssistant();
  const [chatOpen, setChatOpen] = useState(false);
  const { analytics } = useAnalytics();
  if (me.isPending) return <Skeleton lines={4} label="Signing you in" />;
  if (!me.data) {
    window.location.assign(loginUrl(window.location.pathname));
    return null;
  }
  if (!me.data.roles.includes("CUSTOMER")) {
    window.location.assign("/ops");
    return null;
  }
  return (
    <AssistantCtx.Provider value={assistant}>
      <AppShell
        variant="customer"
        brand={
          <Link to="/app" className="brand">
            <BrandMark />
            <span>Aurora Bank</span>
          </Link>
        }
        nav={
          <ul>
            {NAV.map((n) => (
              <li key={n.to}>
                <NavLink to={n.to} end={n.end}>
                  <Icon name={n.icon} />
                  <span>{n.label}</span>
                </NavLink>
              </li>
            ))}
          </ul>
        }
        actions={
          <div className="row">
            <Notifications />
            <span className="user-chip" aria-label="Signed in as">
              <Avatar name={me.data.display_name} />
              <span className="user-name">{me.data.display_name}</span>
            </span>
            <button type="button" className="btn ghost" onClick={() => void logout()}>
              <Icon name="logout" size={18} />
              Sign out
            </button>
          </div>
        }
      >
        <Outlet />
      </AppShell>
      {!window.location.pathname.startsWith("/app/assistant") &&
        (chatOpen ? (
          <ChatPanel
            {...assistant}
            onSend={(t) => void assistant.send(t)}
            onRate={(id, r) => void assistant.rate(id, r)}
            onClear={() => void assistant.clear()}
            suggestions={SUGGESTIONS}
            onClose={() => setChatOpen(false)}
          />
        ) : (
          <button
            type="button"
            className="btn chat-fab"
            onClick={() => {
              setChatOpen(true);
              analytics.track("assistant_open");
            }}
          >
            Ask Aurora
          </button>
        ))}
      <ConsentPrompt />
      {import.meta.env.VITE_ENV === "dev" && <DevOtpInbox />}
    </AssistantCtx.Provider>
  );
}
