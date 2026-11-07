/**
 * Aurora analytics SDK (SPEC 14). Only allow-listed event names and property keys leave the
 * browser, only with ANALYTICS consent, batched (20 events or 5 s), with `sendBeacon` on unload.
 * Session ids are random UUIDs kept in sessionStorage (30-minute inactivity). Never send names,
 * account numbers, amounts typed by the user, or free text — the collector re-validates too.
 */

export const EVENT_NAMES = [
  "page_view",
  "click",
  "session_start",
  "session_end",
  "product_view",
  "product_dwell",
  "reco_impression",
  "reco_click",
  "reco_dismiss",
  "assistant_open",
  "assistant_message",
] as const;
export type EventName = (typeof EVENT_NAMES)[number];

export const PROPERTY_KEYS = [
  "duration_ms",
  "position",
  "dwell_ms",
  "referrer_page",
  "step",
  "variant",
  "result",
  "tab",
] as const;
export type PropertyKey = (typeof PROPERTY_KEYS)[number];
export type Properties = Partial<Record<PropertyKey, string | number | boolean>>;

export interface TrackOptions {
  element_id?: string;
  product_id?: string;
  recommendation_id?: string;
  properties?: Properties;
}

export interface CollectEvent extends TrackOptions {
  event_name: EventName;
  session_id: string;
  page: string;
  device_type: "mobile" | "desktop" | "tablet";
  occurred_at: string;
}

export interface Transport {
  post(events: CollectEvent[]): Promise<void>;
  beacon(events: CollectEvent[]): boolean;
}

export interface AnalyticsOptions {
  transport: Transport;
  hasConsent: () => boolean;
  now?: () => number;
  storage?: Pick<Storage, "getItem" | "setItem" | "removeItem">;
  maxBatch?: number;
  flushMs?: number;
}

const SESSION_KEY = "aurora_sid";
const SESSION_TS = "aurora_sid_ts";
const SESSION_TIMEOUT_MS = 30 * 60 * 1000;
const SAFE = /^[A-Za-z0-9_\-/.]{1,64}$/;
const DIGITS = /\d{6,}/;
const PAGE = /^\/(app|ops)(\/[A-Za-z0-9_-]{1,40}){0,4}$/;

function deviceType(width: number): CollectEvent["device_type"] {
  if (width < 640) return "mobile";
  if (width < 1024) return "tablet";
  return "desktop";
}

/** Route ids (uuids, digits) are replaced so pages never carry identifiers. */
export function normalisePage(pathname: string): string {
  const parts = pathname
    .split("/")
    .filter(Boolean)
    .slice(0, 5)
    .map((p) => (/^[0-9a-f-]{36}$/i.test(p) || /\d{3,}/.test(p) ? "id" : p));
  const page = "/" + parts.join("/");
  return PAGE.test(page) ? page : "/app";
}

function safeProps(props: Properties | undefined): Properties {
  const out: Properties = {};
  for (const key of PROPERTY_KEYS) {
    const v = props?.[key];
    if (v === undefined) continue;
    if (typeof v === "boolean" || (typeof v === "number" && Math.abs(v) < 1e6)) out[key] = v;
    else if (typeof v === "string" && SAFE.test(v) && !DIGITS.test(v) && !v.includes("@")) out[key] = v;
  }
  return out;
}

function safeId(v: string | undefined): string | undefined {
  return v && /^[A-Za-z0-9_-]{1,64}$/.test(v) && !DIGITS.test(v.replace(/-/g, "")) ? v : undefined;
}

export class Analytics {
  private queue: CollectEvent[] = [];
  private timer: ReturnType<typeof setTimeout> | null = null;
  private readonly opts: Required<Omit<AnalyticsOptions, "storage">> & {
    storage: AnalyticsOptions["storage"];
  };

  constructor(opts: AnalyticsOptions) {
    this.opts = {
      now: () => Date.now(),
      maxBatch: 20,
      flushMs: 5000,
      ...opts,
      storage: opts.storage ?? (typeof sessionStorage === "undefined" ? undefined : sessionStorage),
    };
  }

  sessionId(): string {
    const s = this.opts.storage;
    const now = this.opts.now();
    const last = Number(s?.getItem(SESSION_TS) ?? 0);
    let id = s?.getItem(SESSION_KEY) ?? null;
    if (!id || now - last > SESSION_TIMEOUT_MS) {
      id = crypto.randomUUID();
      s?.setItem(SESSION_KEY, id);
    }
    s?.setItem(SESSION_TS, String(now));
    return id;
  }

  track(name: EventName, options: TrackOptions = {}, pathname?: string): void {
    if (!this.opts.hasConsent() || !(EVENT_NAMES as readonly string[]).includes(name)) return;
    const loc = typeof window === "undefined" ? undefined : window.location.pathname;
    const event: CollectEvent = {
      event_name: name,
      session_id: this.sessionId(),
      page: normalisePage(pathname ?? loc ?? "/app"),
      device_type: deviceType(typeof window === "undefined" ? 1280 : window.innerWidth),
      occurred_at: new Date(this.opts.now()).toISOString(),
      properties: safeProps(options.properties),
    };
    const ids = {
      element_id: safeId(options.element_id),
      product_id: safeId(options.product_id),
      recommendation_id: safeId(options.recommendation_id),
    };
    for (const [k, v] of Object.entries(ids)) if (v) (event as unknown as Record<string, string>)[k] = v;
    this.queue.push(event);
    if (this.queue.length >= this.opts.maxBatch) void this.flush();
    else if (!this.timer) this.timer = setTimeout(() => void this.flush(), this.opts.flushMs);
  }

  page(pathname: string): void {
    this.track("page_view", {}, pathname);
  }

  async flush(): Promise<void> {
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
    const batch = this.queue.splice(0, this.opts.maxBatch);
    if (!batch.length) return;
    if (!this.opts.hasConsent()) return; // consent withdrawn while queued: drop
    try {
      await this.opts.transport.post(batch);
    } catch {
      /* analytics must never break the app */
    }
    if (this.queue.length) void this.flush();
  }

  /** On page hide: hand the rest to sendBeacon so it survives navigation. */
  unload(): void {
    if (!this.queue.length || !this.opts.hasConsent()) {
      this.queue = [];
      return;
    }
    this.opts.transport.beacon(this.queue.splice(0));
  }

  /** Consent withdrawn: forget queued events and the session id. */
  reset(): void {
    this.queue = [];
    this.opts.storage?.removeItem(SESSION_KEY);
    this.opts.storage?.removeItem(SESSION_TS);
  }
}

/** Transport to the BFF collector (`POST /api/collect`, CSRF header required). */
export function bffTransport(getCsrf: () => string | null, url = "/api/collect"): Transport {
  return {
    async post(events) {
      const csrf = getCsrf();
      await fetch(url, {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", ...(csrf ? { "X-CSRF-Token": csrf } : {}) },
        body: JSON.stringify({ events }),
        keepalive: true,
      });
    },
    beacon(events) {
      // sendBeacon cannot set headers, so unload batches use keepalive fetch with CSRF instead.
      const csrf = getCsrf();
      void fetch(url, {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", ...(csrf ? { "X-CSRF-Token": csrf } : {}) },
        body: JSON.stringify({ events }),
        keepalive: true,
      });
      return true;
    },
  };
}
