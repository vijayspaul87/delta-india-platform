import type { SeriesMarker, Time, UTCTimestamp } from "lightweight-charts";
import { bucketStart } from "./chartTime";

/** GET /market/ob-signals (engine/analysis/obsignals.py). */
export interface ObSignal {
  time: number;
  close_time: number;
  side: "buy" | "sell";
  entry: number;
  stop: number;
  risk_points: number;
  target_2r: number;
  target_4r: number;
  trend: string;
  /** "idea": every rule met; "filtered": a zone rejection the strategy skipped (near miss) */
  status?:
    | "idea"
    | "filtered"
    | "reversal"
    | "retest"
    | "break"
    | "failed"
    | "confluence"
    | "frvp";
  score?: number;
  max?: number;
  why?: string | null;
  /** the level a FRVP POC retest bounced from */
  level?: number | null;
  /** the 30m order block price was rejected from */
  zone?: { top: number; btm: number; since: number } | null;
}

export interface ObSignals {
  minutes: number;
  trend: "up" | "down" | "none";
  value_area: { val: number; vah: number; poc: number } | null;
  signals: ObSignal[];
  last_bar: number | null;
  note?: string;
}

export const fmtPx = (v: number) =>
  v.toLocaleString("en-US", { maximumFractionDigits: 1 });

/** The first reason a near miss was skipped, short enough for a chart marker. */
export function shortWhy(why: string | null | undefined): string {
  const first = (why ?? "").split(",")[0]?.trim() ?? "";
  if (first.startsWith("against")) return "against 4h trend";
  if (first.startsWith("no clear")) return "no 4h trend";
  if (first.includes("value area")) return "outside value area";
  if (first.startsWith("weak") || first.includes("colour"))
    return "weak candle";
  if (first.startsWith("stop")) return "wide stop";
  return "skipped";
}

/** BUY / SELL markers on the chart's own bars (signal time floored to the chart timeframe). */
export function obMarkers(
  signals: ObSignal[],
  chartMinutes: number,
): SeriesMarker<Time>[] {
  return signals.map((s) => {
    const buy = s.side === "buy";
    const time = bucketStart(s.time, chartMinutes) as UTCTimestamp;
    if (s.status === "confluence")
      // the chart's indicators agree (30m checklist): a probable BUY / SELL with its score
      return {
        time,
        position: buy ? "belowBar" : "aboveBar",
        shape: buy ? "arrowUp" : "arrowDown",
        color: buy ? "#059669" : "#e11d48",
        size: 2,
        text: `★ ${buy ? "BUY" : "SELL"} ${fmtPx(s.entry)} (${s.score ?? "?"}/${s.max ?? 8})`,
      };
    if (s.status === "frvp")
      // with the 4h trend, a pullback to the FRVP 1 POC held: amber, like the profile box
      return {
        time,
        position: buy ? "belowBar" : "aboveBar",
        shape: buy ? "arrowUp" : "arrowDown",
        color: "#d97706",
        text: `POC ${buy ? "BUY" : "SELL"} ${fmtPx(s.entry)}`,
      };
    if (s.status === "break")
      // a zone closed through: it flips; the retest decides (no levels)
      return {
        time,
        position: buy ? "aboveBar" : "belowBar",
        shape: "square",
        color: "#8b5cf6",
        text: `ZONE BROKEN → now ${buy ? "demand" : "supply"}`,
      };
    if (s.status === "failed")
      // a reversal whose level gave way: a false break, the old trend goes on
      return {
        time,
        position: buy ? "belowBar" : "aboveBar",
        shape: buy ? "arrowUp" : "arrowDown",
        color: buy ? "#15803d" : "#b91c1c",
        text: `FALSE BREAK ${buy ? "BUY" : "SELL"} ${fmtPx(s.entry)}`,
      };
    if (s.status === "retest")
      // a missed idea's level retested and held: a probable BUY / SELL, bold colours
      return {
        time,
        position: buy ? "belowBar" : "aboveBar",
        shape: buy ? "arrowUp" : "arrowDown",
        color: buy ? "#15803d" : "#b91c1c",
        size: 2,
        text: `PROBABLE ${buy ? "BUY" : "SELL"} ${fmtPx(s.entry)} (retest)`,
      };
    if (s.status === "reversal")
      // a possible 30m trend reversal (a change of character): blue, own risk
      return {
        time,
        position: buy ? "belowBar" : "aboveBar",
        shape: buy ? "arrowUp" : "arrowDown",
        color: "#2563eb",
        text: `REVERSAL ${buy ? "↑ BUY?" : "↓ SELL?"} ${fmtPx(s.entry)}`,
      };
    if (s.status === "filtered")
      // a near miss: every rule but the value area; grey, with the reason
      return {
        time,
        position: buy ? "belowBar" : "aboveBar",
        shape: "circle",
        color: "#9ca3af",
        text: `${buy ? "BUY?" : "SELL?"} ${fmtPx(s.entry)} · ${shortWhy(s.why)}`,
      };
    return {
      time,
      position: buy ? "belowBar" : "aboveBar",
      shape: buy ? "arrowUp" : "arrowDown",
      color: buy ? "#16a34a" : "#dc2626",
      text: `${buy ? "BUY" : "SELL"} ${fmtPx(s.entry)}`,
    };
  });
}

export interface PxLine {
  price: number;
  title: string;
  color: string;
  dotted?: boolean;
  /** false: no price tag on the axis (a quiet level; the line and its title are enough) */
  axis?: boolean;
}

/** Price lines: the value area (VAH / POC / VAL) and the newest signal's entry, stop and 2R /
 * 4R targets while it is fresh (`freshS` after its candle closed). */
export function obLines(
  d: ObSignals | undefined,
  showVA: boolean,
  showOB: boolean,
  now: number,
  freshS = 6 * 3600,
): PxLine[] {
  const out: PxLine[] = [];
  if (!d) return out;
  const va = d.value_area;
  if (showVA && va) {
    out.push(
      {
        price: va.vah,
        title: "VAH (value area high)",
        color: "#7c3aed",
        dotted: true,
      },
      { price: va.poc, title: "POC", color: "#7c3aed" },
      {
        price: va.val,
        title: "VAL (value area low)",
        color: "#7c3aed",
        dotted: true,
      },
    );
  }
  const ideas = d.signals.filter(
    (s) =>
      !s.status ||
      s.status === "idea" ||
      s.status === "retest" ||
      s.status === "failed" ||
      s.status === "confluence" ||
      s.status === "frvp",
  );
  const last = ideas[ideas.length - 1]; // entry / stop / target lines: ideas and retests
  if (showOB && last && now - last.close_time <= freshS) {
    const tag =
      (last.status === "retest" ? "PROBABLE " : "") +
      (last.side === "buy" ? "BUY" : "SELL");
    out.push(
      { price: last.entry, title: `${tag} idea entry`, color: "#2563eb" },
      { price: last.stop, title: "idea stop (1R)", color: "#dc2626" },
      {
        price: last.target_2r,
        title: "idea target 2R",
        color: "#16a34a",
        dotted: true,
      },
      {
        price: last.target_4r,
        title: "idea target 4R",
        color: "#16a34a",
        dotted: true,
      },
    );
  }
  return out;
}
