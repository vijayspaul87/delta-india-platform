// Dead-man switch state for the header, from the Execution agent's health report.
import type { AgentHealth } from "./api";

export type DeadmanState = "ok" | "failing" | "stale" | "off";

export interface DeadmanStatus {
  state: DeadmanState;
  label: string;
  detail: string;
}

const STALE_S = 30;

/** Short, owner-readable reason for a Delta error message (the code is after the last ': '). */
export function deadmanReason(error: string): string {
  if (error.includes("ip_not_whitelisted"))
    return "IP not whitelisted on the trade key";
  if (/signature mismatch/i.test(error)) return "wrong trade API secret";
  if (/invalid_api_key|InvalidApiKey/i.test(error))
    return "trade API key not recognised";
  if (/expired_signature/i.test(error)) return "Mac clock is off";
  return error.length > 80 ? error.slice(0, 80) + "…" : error;
}

export function deadmanStatus(
  health: AgentHealth,
  nowS: number,
): DeadmanStatus {
  const h = health.execution;
  if (!h) {
    return {
      state: "off",
      label: "Trading off",
      detail: "The Execution agent is not running (trading-up starts it).",
    };
  }
  const ts = typeof h.ts === "number" ? h.ts : 0;
  if (nowS - ts > STALE_S) {
    return {
      state: "stale",
      label: "Execution not responding",
      detail: `No health report for ${Math.round(nowS - ts)} s.`,
    };
  }
  if (h.deadman_registered === true) {
    return {
      state: "ok",
      label: "Dead-man on",
      detail: "Delta will cancel open orders if Execution crashes or hangs. An update or restart keeps them.",
    };
  }
  const err = typeof h.deadman_error === "string" ? h.deadman_error : "";
  return {
    state: "failing",
    label: `Dead-man failing${err ? ": " + deadmanReason(err) : ""}`,
    detail: err || "Registration with Delta has not succeeded yet.",
  };
}
