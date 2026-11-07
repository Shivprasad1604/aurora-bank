/** India locale formatting (SPEC 4): INR en-IN, dates "DD MMM YYYY" in IST. */

export interface MoneyValue {
  amount_minor: number;
  currency: string;
}

const inrFmt = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

/** Integer paise → "₹1,00,000.00". Division happens only here, for display. */
export function formatMoney(m: MoneyValue | number): string {
  const minor = typeof m === "number" ? m : m.amount_minor;
  const sign = minor < 0 ? "-" : "";
  const abs = Math.abs(minor);
  const rupees = Math.trunc(abs / 100);
  const paise = abs % 100;
  const whole = inrFmt.format(rupees).replace(/\.00$/, "");
  return `${sign}${whole}.${String(paise).padStart(2, "0")}`;
}

/** Compact form for charts and tiles: ₹1.2L, ₹3.4Cr. */
export function formatMoneyShort(minor: number): string {
  const r = minor / 100;
  const abs = Math.abs(r);
  if (abs >= 1e7) return `₹${(r / 1e7).toFixed(1)}Cr`;
  if (abs >= 1e5) return `₹${(r / 1e5).toFixed(1)}L`;
  if (abs >= 1e3) return `₹${(r / 1e3).toFixed(1)}K`;
  return `₹${r.toFixed(0)}`;
}

/** Rupees typed by a user → integer paise (no float arithmetic on money). */
export function parseRupeesToMinor(input: string): number | null {
  const s = input.replace(/[₹,\s]/g, "");
  const m = /^(\d{1,12})(?:\.(\d{1,2}))?$/.exec(s);
  if (!m) return null;
  return Number(m[1]) * 100 + Number((m[2] ?? "").padEnd(2, "0"));
}

const dateFmt = new Intl.DateTimeFormat("en-IN", {
  day: "2-digit",
  month: "short",
  year: "numeric",
  timeZone: "Asia/Kolkata",
});
const timeFmt = new Intl.DateTimeFormat("en-IN", {
  hour: "2-digit",
  minute: "2-digit",
  hour12: true,
  timeZone: "Asia/Kolkata",
});

/** UTC ISO → "14 Sep 2026" (IST). */
export function formatDate(iso: string | Date): string {
  const parts = dateFmt.formatToParts(typeof iso === "string" ? new Date(iso) : iso);
  const get = (t: string) => parts.find((p) => p.type === t)?.value ?? "";
  return `${get("day")} ${get("month")} ${get("year")}`;
}

export function formatDateTime(iso: string | Date): string {
  const d = typeof iso === "string" ? new Date(iso) : iso;
  return `${formatDate(d)}, ${timeFmt.format(d)} IST`;
}

export function formatPercent(v: number, digits = 1): string {
  return `${(v * 100).toFixed(digits)}%`;
}
