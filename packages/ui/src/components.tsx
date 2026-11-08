/* Aurora shared UI (SPEC 16.1). Accessible by default: labelled controls, keyboard support,
   visible focus, aria-live for async status, colour never the only signal. */
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
} from "react";
import { Icon } from "./icons";
import { formatMoney, type MoneyValue } from "./format";

// ------------------------------------------------------------------ layout
export interface NavItem {
  to: string;
  label: string;
  current?: boolean;
}

export function AppShell(props: {
  brand: ReactNode;
  nav: ReactNode;
  actions?: ReactNode;
  variant?: "customer" | "ops";
  children: ReactNode;
}) {
  return (
    <div className={`shell shell-${props.variant ?? "customer"}`}>
      <a className="skip-link" href="#main">
        Skip to main content
      </a>
      <header className="topbar">
        {props.brand}
        <span className="spacer" />
        {props.actions}
      </header>
      <div className="body">
        <nav className="sidenav" aria-label="Main">
          {props.nav}
        </nav>
        <main id="main" className="main" tabIndex={-1}>
          {props.children}
        </main>
      </div>
    </div>
  );
}

export function Card(props: {
  title?: ReactNode;
  action?: ReactNode;
  children: ReactNode;
  className?: string;
  as?: "section" | "article" | "div";
  labelledBy?: string;
}) {
  const id = useId();
  const Tag = props.as ?? "section";
  return (
    <Tag className={`card ${props.className ?? ""}`} aria-labelledby={props.title ? id : undefined}>
      {(props.title || props.action) && (
        <header>
          {props.title && <h2 id={id}>{props.title}</h2>}
          {props.action}
        </header>
      )}
      {props.children}
    </Tag>
  );
}

export function StatTile(props: { label: string; value: ReactNode; hint?: ReactNode; tone?: Tone }) {
  return (
    <div className="card stat" role="group" aria-label={props.label}>
      <div className="label">{props.label}</div>
      <div className="value">{props.value}</div>
      {props.hint && <div className={`small ${props.tone ? "" : "muted"}`}>{props.hint}</div>}
    </div>
  );
}

// ------------------------------------------------------------------ data display
export function Money(props: { value: MoneyValue | number; direction?: "DR" | "CR"; className?: string }) {
  const text = formatMoney(props.value);
  const sign = props.direction === "DR" ? "−" : props.direction === "CR" ? "+" : "";
  return (
    <span
      className={`money ${props.direction === "CR" ? "credit" : props.direction === "DR" ? "debit" : ""} ${props.className ?? ""}`}
    >
      {sign}
      {text}
      {props.direction && <span className="sr-only">{props.direction === "CR" ? " credit" : " debit"}</span>}
    </span>
  );
}

export type Tone = "success" | "warning" | "danger" | "info" | "neutral";

const STATUS_TONES: Record<string, Tone> = {
  COMPLETED: "success",
  ACTIVE: "success",
  ALLOW: "success",
  RESOLVED: "success",
  APPROVED: "success",
  EXECUTED: "success",
  SETTLED: "success",
  COOLING: "warning",
  PENDING: "warning",
  AWAITING_AUTH: "warning",
  STEP_UP: "warning",
  HELD: "warning",
  HOLD: "warning",
  MEDIUM: "warning",
  OPEN: "info",
  ASSIGNED: "info",
  INVESTIGATING: "info",
  SENT_TO_NETWORK: "info",
  AUTHORISED: "info",
  INITIATED: "info",
  BLOCKED: "danger",
  BLOCK: "danger",
  REJECTED: "danger",
  REVERSED: "danger",
  CANCELLED: "neutral",
  FAILED: "danger",
  CRITICAL: "danger",
  HIGH: "danger",
  DELETED: "neutral",
};

export function StatusBadge(props: { status: string; tone?: Tone; label?: string }) {
  const tone = props.tone ?? STATUS_TONES[props.status] ?? "neutral";
  const icon = tone === "success" ? "✓" : tone === "danger" ? "!" : tone === "warning" ? "◷" : "•";
  return (
    <span className={`badge ${tone}`}>
      <span aria-hidden="true">{icon}</span>
      {props.label ?? props.status.replace(/_/g, " ").toLowerCase()}
    </span>
  );
}

export interface Column<T> {
  key: string;
  header: string;
  render: (row: T) => ReactNode;
  sortValue?: (row: T) => string | number;
  numeric?: boolean;
}

/** Sortable, paginated, keyboard-accessible table (Enter/Space activate a row). */
export function DataTable<T>(props: {
  caption: string;
  columns: Column<T>[];
  rows: T[];
  rowKey: (row: T) => string;
  pageSize?: number;
  onRowClick?: (row: T) => void;
  empty?: ReactNode;
  captionHidden?: boolean;
}) {
  const [sort, setSort] = useState<{ key: string; dir: 1 | -1 } | null>(null);
  const [page, setPage] = useState(0);
  const size = props.pageSize ?? 10;
  const sorted = useMemo(() => {
    if (!sort) return props.rows;
    const col = props.columns.find((c) => c.key === sort.key);
    if (!col?.sortValue) return props.rows;
    const get = col.sortValue;
    return [...props.rows].sort((a, b) => (get(a) > get(b) ? 1 : get(a) < get(b) ? -1 : 0) * sort.dir);
  }, [props.rows, props.columns, sort]);
  const pages = Math.max(1, Math.ceil(sorted.length / size));
  const current = Math.min(page, pages - 1);
  const visible = sorted.slice(current * size, current * size + size);
  if (!props.rows.length && props.empty) return <>{props.empty}</>;
  const onKey = (row: T) => (e: KeyboardEvent<HTMLTableRowElement>) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      props.onRowClick?.(row);
    }
  };
  return (
    <div>
      <div className="table-wrap">
        <table className="data">
          <caption className={props.captionHidden ? "sr-only" : "muted small"} style={{ textAlign: "left" }}>
            {props.caption}
          </caption>
          <thead>
            <tr>
              {props.columns.map((c) => {
                const active = sort?.key === c.key;
                return (
                  <th
                    key={c.key}
                    scope="col"
                    className={c.numeric ? "num" : undefined}
                    aria-sort={active ? (sort!.dir === 1 ? "ascending" : "descending") : undefined}
                  >
                    {c.sortValue ? (
                      <button
                        type="button"
                        onClick={() =>
                          setSort(active && sort!.dir === 1 ? { key: c.key, dir: -1 } : { key: c.key, dir: 1 })
                        }
                      >
                        {c.header}
                        <span aria-hidden="true">{active ? (sort!.dir === 1 ? " ▲" : " ▼") : " ↕"}</span>
                      </button>
                    ) : (
                      c.header
                    )}
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {visible.map((row) => (
              <tr
                key={props.rowKey(row)}
                data-clickable={props.onRowClick ? "true" : undefined}
                tabIndex={props.onRowClick ? 0 : undefined}
                onClick={props.onRowClick ? () => props.onRowClick!(row) : undefined}
                onKeyDown={props.onRowClick ? onKey(row) : undefined}
              >
                {props.columns.map((c) => (
                  <td key={c.key} className={c.numeric ? "num" : undefined}>
                    {c.render(row)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {pages > 1 && (
        <nav className="pager" aria-label={`${props.caption} pages`}>
          <button className="btn secondary" type="button" disabled={current === 0} onClick={() => setPage(current - 1)}>
            Previous
          </button>
          <span aria-live="polite">
            Page {current + 1} of {pages}
          </span>
          <button
            className="btn secondary"
            type="button"
            disabled={current >= pages - 1}
            onClick={() => setPage(current + 1)}
          >
            Next
          </button>
        </nav>
      )}
    </div>
  );
}

export function Timeline(props: { items: { id: string; title: ReactNode; meta?: ReactNode; body?: ReactNode }[] }) {
  return (
    <ol className="timeline">
      {props.items.map((i) => (
        <li key={i.id}>
          <div>
            <strong>{i.title}</strong>
          </div>
          {i.meta && <div className="small muted">{i.meta}</div>}
          {i.body && <div className="small">{i.body}</div>}
        </li>
      ))}
    </ol>
  );
}

// ------------------------------------------------------------------ states
export function Skeleton(props: { lines?: number; height?: number; label?: string }) {
  return (
    <div role="status" aria-live="polite" aria-busy="true" className="stack">
      <span className="sr-only">{props.label ?? "Loading…"}</span>
      {Array.from({ length: props.lines ?? 3 }, (_, i) => (
        <div key={i} className="skeleton" style={{ height: props.height ?? 16, width: `${90 - i * 12}%` }} />
      ))}
    </div>
  );
}

export function EmptyState(props: { title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="empty">
      <h3>{props.title}</h3>
      {props.children && <p className="muted">{props.children}</p>}
      {props.action}
    </div>
  );
}

export function ErrorState(props: {
  title?: string;
  message: string;
  referenceId?: string | null;
  onRetry?: () => void;
}) {
  return (
    <div className="error-state alert danger" role="alert">
      <h3>{props.title ?? "Something went wrong"}</h3>
      <p>{props.message}</p>
      {props.referenceId && (
        <p className="small">
          Reference: <code>{props.referenceId}</code> — quote this if you contact support.
        </p>
      )}
      {props.onRetry && (
        <button type="button" className="btn secondary" onClick={props.onRetry}>
          Try again
        </button>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ inputs
export function Field(props: {
  label: string;
  hint?: string;
  error?: string;
  children: (ids: { id: string; describedBy?: string; invalid: boolean }) => ReactNode;
}) {
  const id = useId();
  const hintId = `${id}-hint`;
  const errId = `${id}-err`;
  const describedBy = [props.hint ? hintId : null, props.error ? errId : null].filter(Boolean).join(" ") || undefined;
  return (
    <div className="field">
      <label htmlFor={id}>{props.label}</label>
      {props.children({ id, describedBy, invalid: Boolean(props.error) })}
      {props.hint && (
        <span id={hintId} className="hint">
          {props.hint}
        </span>
      )}
      {props.error && (
        <span id={errId} className="error" role="alert">
          {props.error}
        </span>
      )}
    </div>
  );
}

/** One-time password entry: 6 boxes, paste-friendly, arrow/backspace navigation. */
export function OtpInput(props: {
  length?: number;
  onComplete: (code: string) => void;
  label?: string;
  disabled?: boolean;
}) {
  const n = props.length ?? 6;
  const [digits, setDigits] = useState<string[]>(Array(n).fill(""));
  const refs = useRef<(HTMLInputElement | null)[]>([]);
  const groupId = useId();
  const set = (i: number, v: string) => {
    const next = [...digits];
    next[i] = v;
    setDigits(next);
    if (next.every((d) => d !== "")) props.onComplete(next.join(""));
  };
  return (
    <fieldset className="field" style={{ border: "none", padding: 0, margin: 0 }} disabled={props.disabled}>
      <legend id={groupId} style={{ fontWeight: 600, fontSize: "0.9rem", marginBottom: 4 }}>
        {props.label ?? "One-time password"}
      </legend>
      <div className="otp">
        {digits.map((d, i) => (
          <input
            key={i}
            ref={(el) => {
              refs.current[i] = el;
            }}
            inputMode="numeric"
            autoComplete={i === 0 ? "one-time-code" : "off"}
            aria-label={`Digit ${i + 1} of ${n}`}
            maxLength={1}
            value={d}
            onChange={(e) => {
              const v = e.target.value.replace(/\D/g, "").slice(-1);
              set(i, v);
              if (v && i < n - 1) refs.current[i + 1]?.focus();
            }}
            onPaste={(e) => {
              const text = e.clipboardData.getData("text").replace(/\D/g, "").slice(0, n);
              if (text.length === n) {
                e.preventDefault();
                setDigits(text.split(""));
                props.onComplete(text);
              }
            }}
            onKeyDown={(e) => {
              if (e.key === "Backspace" && !digits[i] && i > 0) refs.current[i - 1]?.focus();
              if (e.key === "ArrowLeft" && i > 0) refs.current[i - 1]?.focus();
              if (e.key === "ArrowRight" && i < n - 1) refs.current[i + 1]?.focus();
            }}
          />
        ))}
      </div>
    </fieldset>
  );
}

export function Stepper(props: { steps: string[]; current: number }) {
  return (
    <ol className="stepper" aria-label="Progress">
      {props.steps.map((s, i) => (
        <li
          key={s}
          aria-current={i === props.current ? "step" : undefined}
          className={i < props.current ? "done" : undefined}
        >
          <span className="sr-only">{i < props.current ? "Completed: " : i === props.current ? "Current: " : ""}</span>
          {i + 1}. {s}
        </li>
      ))}
    </ol>
  );
}

export function FilterBar(props: { children: ReactNode; label?: string }) {
  return (
    <div className="filterbar" role="search" aria-label={props.label ?? "Filters"}>
      {props.children}
    </div>
  );
}

export function DateRangePicker(props: {
  from: string;
  to: string;
  onChange: (range: { from: string; to: string }) => void;
}) {
  const id = useId();
  return (
    <fieldset className="row" style={{ border: "none", padding: 0, margin: 0 }}>
      <legend className="sr-only">Date range</legend>
      <div className="field">
        <label htmlFor={`${id}-from`}>From</label>
        <input
          id={`${id}-from`}
          type="date"
          value={props.from}
          max={props.to || undefined}
          onChange={(e) => props.onChange({ from: e.target.value, to: props.to })}
        />
      </div>
      <div className="field">
        <label htmlFor={`${id}-to`}>To</label>
        <input
          id={`${id}-to`}
          type="date"
          value={props.to}
          min={props.from || undefined}
          onChange={(e) => props.onChange({ from: props.from, to: e.target.value })}
        />
      </div>
    </fieldset>
  );
}

// ------------------------------------------------------------------ overlays
function useDialog(open: boolean) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) {
      if (typeof d.showModal === "function") d.showModal();
      else d.setAttribute("open", "");
    } else if (!open && d.open) {
      if (typeof d.close === "function") d.close();
      else d.removeAttribute("open");
    }
  }, [open]);
  return ref;
}

/** Explicit confirmation for consequential actions (money movement, freezes, approvals). */
export function ConfirmDialog(props: {
  open: boolean;
  title: string;
  children: ReactNode;
  confirmLabel: string;
  tone?: "danger" | "primary";
  busy?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  const ref = useDialog(props.open);
  const id = useId();
  return (
    <dialog ref={ref} className="dialog" aria-labelledby={id} onCancel={props.onCancel}>
      <div className="dialog-body stack">
        <h2 id={id}>{props.title}</h2>
        <div>{props.children}</div>
        <div className="row" style={{ justifyContent: "flex-end" }}>
          <button type="button" className="btn secondary" onClick={props.onCancel}>
            Cancel
          </button>
          <button
            type="button"
            className={`btn ${props.tone === "danger" ? "danger" : ""}`}
            onClick={props.onConfirm}
            disabled={props.busy}
          >
            {props.busy ? "Working…" : props.confirmLabel}
          </button>
        </div>
      </div>
    </dialog>
  );
}

export function Drawer(props: { open: boolean; title: string; onClose: () => void; children: ReactNode }) {
  const ref = useDialog(props.open);
  const id = useId();
  return (
    <dialog ref={ref} className="drawer" aria-labelledby={id} onCancel={props.onClose}>
      <div className="dialog-body stack">
        <div className="row" style={{ justifyContent: "space-between" }}>
          <h2 id={id} style={{ margin: 0 }}>
            {props.title}
          </h2>
          <button type="button" className="btn ghost" onClick={props.onClose} aria-label="Close">
            ✕
          </button>
        </div>
        {props.open && props.children}
      </div>
    </dialog>
  );
}

// ------------------------------------------------------------------ tabs
export function Tabs(props: {
  label: string;
  tabs: { id: string; label: string; content: ReactNode }[];
  value?: string;
  onChange?: (id: string) => void;
}) {
  const [inner, setInner] = useState(props.tabs[0]?.id ?? "");
  const active = props.value ?? inner;
  const base = useId();
  const select = (id: string) => {
    setInner(id);
    props.onChange?.(id);
  };
  const onKey = (e: KeyboardEvent<HTMLButtonElement>, i: number) => {
    const d = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
    if (!d) return;
    const next = props.tabs[(i + d + props.tabs.length) % props.tabs.length]!;
    select(next.id);
    document.getElementById(`${base}-tab-${next.id}`)?.focus();
  };
  return (
    <div className="tabs">
      <div role="tablist" aria-label={props.label}>
        {props.tabs.map((t, i) => (
          <button
            key={t.id}
            id={`${base}-tab-${t.id}`}
            role="tab"
            type="button"
            aria-selected={t.id === active}
            aria-controls={`${base}-panel-${t.id}`}
            tabIndex={t.id === active ? 0 : -1}
            onClick={() => select(t.id)}
            onKeyDown={(e) => onKey(e, i)}
          >
            {t.label}
          </button>
        ))}
      </div>
      {props.tabs.map((t) => (
        <div
          key={t.id}
          id={`${base}-panel-${t.id}`}
          role="tabpanel"
          aria-labelledby={`${base}-tab-${t.id}`}
          hidden={t.id !== active}
        >
          {t.id === active && t.content}
        </div>
      ))}
    </div>
  );
}

// ------------------------------------------------------------------ toasts
interface ToastMsg {
  id: number;
  text: string;
}
const ToastCtx = createContext<(text: string) => void>(() => undefined);

export function ToastProvider(props: { children: ReactNode }) {
  const [items, setItems] = useState<ToastMsg[]>([]);
  const push = useCallback((text: string) => {
    const id = Date.now() + Math.random();
    setItems((x) => [...x, { id, text }]);
    setTimeout(() => setItems((x) => x.filter((t) => t.id !== id)), 6000);
  }, []);
  return (
    <ToastCtx.Provider value={push}>
      {props.children}
      <div className="toasts" role="status" aria-live="polite">
        {items.map((t) => (
          <div key={t.id} className="toast">
            {t.text}
          </div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}

export function useToast(): (text: string) => void {
  return useContext(ToastCtx);
}

// ------------------------------------------------------------------ consent
export function ConsentBanner(props: { onAccept: () => void; onManage: () => void; onDecline: () => void }) {
  return (
    <section className="card consent-banner" aria-label="Privacy choices">
      <p style={{ marginTop: 0 }}>
        Aurora can use anonymous app usage data to improve the app, and your transactions to personalise
        recommendations. You choose — change it any time in Privacy settings.
      </p>
      <div className="row">
        <button type="button" className="btn" onClick={props.onAccept}>
          Allow analytics and personalisation
        </button>
        <button type="button" className="btn secondary" onClick={props.onDecline}>
          Not now
        </button>
        <button type="button" className="btn ghost" onClick={props.onManage}>
          Manage choices
        </button>
      </div>
    </section>
  );
}

// ------------------------------------------------------------------ chat
export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  status?: string | null;
  messageId?: string | null;
  rating?: "UP" | "DOWN" | null;
}

/** Presentational chat panel; streaming and persistence live in the app. */
export function ChatPanel(props: {
  messages: ChatMessage[];
  busy: boolean;
  suggestions: string[];
  onSend: (text: string) => void;
  onRate: (messageId: string, rating: "UP" | "DOWN") => void;
  onClear: () => void;
  onClose?: () => void;
  full?: boolean;
}) {
  const [text, setText] = useState("");
  const inputId = useId();
  const logRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    logRef.current?.scrollTo({ top: logRef.current.scrollHeight });
  }, [props.messages]);
  const send = () => {
    const t = text.trim();
    if (!t || props.busy) return;
    props.onSend(t);
    setText("");
  };
  return (
    <section className={`card chat-panel ${props.full ? "full" : ""}`} aria-label="Aurora assistant">
      <header className="row" style={{ justifyContent: "space-between", marginBottom: 8 }}>
        <h2 style={{ margin: 0 }}>Aurora assistant</h2>
        <div className="row">
          <button type="button" className="btn ghost small" onClick={props.onClear}>
            Clear history
          </button>
          {props.onClose && (
            <button type="button" className="btn ghost" onClick={props.onClose} aria-label="Close assistant">
              ✕
            </button>
          )}
        </div>
      </header>
      <div ref={logRef} className="chat-log" role="log" aria-live="polite" aria-relevant="additions text">
        {!props.messages.length && (
          <div className="chat-welcome">
            <span className="chat-welcome-icon">
              <Icon name="sparkle" size={24} />
            </span>
            <h3>Hi, I'm Aurora</h3>
            <p className="muted small">
              Ask about your balances, spending, alerts or Aurora products. I can't move money — I'll link you to the
              right page instead.
            </p>
          </div>
        )}
        {props.messages.map((m) => (
          <div key={m.id} className={`msg ${m.role}`}>
            {m.status && (
              <div>
                <span className="chip">{m.status}</span>
              </div>
            )}
            <MarkdownLite text={m.content} />
            {m.role === "assistant" && m.messageId && (
              <div className="row small" style={{ marginTop: 6 }}>
                <button
                  type="button"
                  className="btn ghost small"
                  aria-pressed={m.rating === "UP"}
                  aria-label="Helpful"
                  onClick={() => props.onRate(m.messageId!, "UP")}
                >
                  👍
                </button>
                <button
                  type="button"
                  className="btn ghost small"
                  aria-pressed={m.rating === "DOWN"}
                  aria-label="Not helpful"
                  onClick={() => props.onRate(m.messageId!, "DOWN")}
                >
                  👎
                </button>
              </div>
            )}
          </div>
        ))}
      </div>
      {!props.messages.length && (
        <div className="row small" aria-label="Suggested questions">
          {props.suggestions.map((s) => (
            <button
              key={s}
              type="button"
              className="btn secondary small"
              onClick={() => props.onSend(s)}
              disabled={props.busy}
            >
              {s}
            </button>
          ))}
        </div>
      )}
      <form
        className="row"
        style={{ marginTop: 8 }}
        onSubmit={(e) => {
          e.preventDefault();
          send();
        }}
      >
        <label htmlFor={inputId} className="sr-only">
          Message
        </label>
        <input
          id={inputId}
          style={{ flex: 1 }}
          value={text}
          maxLength={2000}
          placeholder="Ask about your money…"
          onChange={(e) => setText(e.target.value)}
        />
        <button type="submit" className="btn" disabled={props.busy || !text.trim()}>
          {props.busy ? "…" : "Send"}
        </button>
      </form>
    </section>
  );
}

/**
 * Safe markdown subset: text nodes only (React escapes), links limited to in-app paths.
 * `//host` is protocol-relative (another site), so a path may not start with two slashes.
 */
export function MarkdownLite(props: { text: string }) {
  const parts: ReactNode[] = [];
  const re = /\[([^\]]{1,80})\]\((\/(?!\/)[A-Za-z0-9/_-]{0,80})\)|\*\*([^*]{1,200})\*\*|_([^_]{1,300})_/g;
  let last = 0;
  let m: RegExpExecArray | null;
  let k = 0;
  while ((m = re.exec(props.text))) {
    parts.push(props.text.slice(last, m.index));
    if (m[1] && m[2])
      parts.push(
        <a key={k++} href={m[2]}>
          {m[1]}
        </a>,
      );
    else if (m[3]) parts.push(<strong key={k++}>{m[3]}</strong>);
    else if (m[4]) parts.push(<em key={k++}>{m[4]}</em>);
    last = m.index + m[0].length;
  }
  parts.push(props.text.slice(last));
  return <div>{parts}</div>;
}
