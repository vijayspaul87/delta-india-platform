// Display helpers. API money values are decimal strings; num() converts for display only.
import type { Dec } from "./api";

export function num(v: Dec | undefined): number | null {
  if (v === null || v === undefined || v === "") return null;
  const n = typeof v === "number" ? v : Number(v);
  return Number.isFinite(n) ? n : null;
}

export function fmt(v: Dec | undefined, digits = 2): string {
  const n = num(v);
  if (n === null) return "—";
  return n.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

/** Price with as many decimals as the tick size needs. */
export function price(v: Dec | undefined, tick?: Dec): string {
  return fmt(v, decimalsOf(tick));
}

export function decimalsOf(tick?: Dec): number {
  if (tick === null || tick === undefined) return 2;
  const s = String(tick);
  if (s.includes("e-")) return Number(s.split("e-")[1]);
  const i = s.indexOf(".");
  return i < 0 ? 0 : s.replace(/0+$/, "").length - i - 1;
}

export function signed(v: Dec | undefined, digits = 2): string {
  const n = num(v);
  if (n === null) return "—";
  return (n > 0 ? "+" : "") + fmt(n, digits);
}

export function pct(v: Dec | undefined, digits = 2): string {
  const n = num(v);
  return n === null ? "—" : `${n > 0 ? "+" : ""}${n.toFixed(digits)}%`;
}

export function rate(v: Dec | undefined): string {
  const n = num(v);
  return n === null ? "—" : `${(n * 100).toFixed(4).replace(/0+$/, "").replace(/\.$/, "")}%`;
}

export function pnlClass(v: Dec | undefined): string {
  const n = num(v);
  return n === null || n === 0 ? "" : n > 0 ? "pos" : "neg";
}

export function time(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "—";
  return d.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

export function ago(iso: string | number | null | undefined, now = Date.now()): string {
  if (iso === null || iso === undefined) return "—";
  const t = typeof iso === "number" ? iso * 1000 : new Date(iso).getTime();
  if (Number.isNaN(t)) return "—";
  return duration((now - t) / 1000) + " ago";
}

export function duration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds)) return "—";
  const s = Math.max(0, Math.round(seconds));
  if (s < 60) return `${s}s`;
  if (s < 3600) return `${Math.floor(s / 60)}m ${s % 60}s`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m`;
  return `${Math.floor(s / 86400)}d ${Math.floor((s % 86400) / 3600)}h`;
}

/** A short device label from a user-agent string. */
export function deviceName(ua: string | null | undefined): string {
  if (!ua) return "unknown device";
  const os = /iPhone|iPad/.test(ua)
    ? "iPhone/iPad"
    : /Android/.test(ua)
      ? "Android"
      : /Mac OS X/.test(ua)
        ? "Mac"
        : /Windows/.test(ua)
          ? "Windows"
          : /Linux/.test(ua)
            ? "Linux"
            : "other";
  const br = /Edg\//.test(ua)
    ? "Edge"
    : /Chrome\//.test(ua)
      ? "Chrome"
      : /Firefox\//.test(ua)
        ? "Firefox"
        : /Safari\//.test(ua)
          ? "Safari"
          : /curl|python|httpx/i.test(ua)
            ? "script"
            : "browser";
  return `${br} on ${os}`;
}

/** An order action's outcome for a message: "done", "rejected (Risk's reason)" or
 * "failed (the exchange's error)". */
export function outcome(r: {
  status: string;
  reject_reason?: string | null;
  error?: string | null;
}): string {
  let why = r.reject_reason || r.error;
  // Delta's codes in plain words
  if (why?.includes("immediate_execution_stop_order"))
    why = "price is already past that stop, it would trigger at once";
  return `${r.status}${why ? ` (${why})` : ""}`;
}

/** Signed dollars, one style everywhere: "+$1,234.50" / "−$4.10" / "$0.00" / "—" (no value). */
export function signedUsd(v: Dec | null | undefined): string {
  const n = num(v);
  if (n === null) return "—";
  if (Math.abs(n) < 0.005) return "$0.00";
  return `${n > 0 ? "+" : "\u2212"}$${fmt(Math.abs(n))}`;
}
