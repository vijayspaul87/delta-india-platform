import type { SeriesMarker, Time, UTCTimestamp } from "lightweight-charts";
import { bucketStart } from "./chartTime";
import { type PxLine } from "./obSignals";

/** GET /market/smc (engine/analysis/smc.py): smart money concepts on the chart's timeframe. */
export interface SmcSignal {
  time: number;
  close_time: number;
  side: "buy" | "sell";
  entry: number;
  stop: number;
  risk_points: number;
  target_2r: number;
  target_4r: number;
  trend: string;
  status: "idea";
  score: number;
  max: number;
  why: string;
  zone: { top: number; btm: number; since: number };
}

export interface SmcData {
  symbol?: string;
  minutes: number;
  trend: "up" | "down" | "none";
  events: {
    time: number;
    kind: "BOS" | "CHoCH";
    side: "up" | "down";
    level: number;
    from: number;
  }[];
  gaps: { side: "up" | "down"; top: number; btm: number; since: number }[];
  sweeps: { time: number; side: "up" | "down"; level: number }[];
  signals: SmcSignal[];
  range: {
    high: number;
    low: number;
    eq: number;
    zone: "premium" | "discount";
  } | null;
  last_bar: number | null;
  price?: number;
  note?: string;
  record?: SmcRecord;
}

/** How these signals have done: the newest backtest-lab run and the live paper trades. */
export interface SmcRecord {
  minutes: number;
  tested: boolean;
  lab: {
    run: number;
    verdict: string;
    trades: number;
    avg_r: number | null;
    win_rate: number | null;
  } | null;
  paper: {
    strategy: string;
    closed: number;
    open: number;
    wins: number;
    avg_r: number | null;
  } | null;
}

const tf = (m: number) => (m % 60 === 0 ? `${m / 60}h` : `${m}m`);
const sr = (v: number | null) =>
  `${(v ?? 0) >= 0 ? "+" : "−"}${Math.abs(v ?? 0).toFixed(2)}R`;

/** One line on the record, shown under the SMC signal (and its tone: losing reads red). */
export function smcRecordLine(
  r: SmcRecord | undefined,
): { text: string; tone: "neg" | "pos" | "muted" } | null {
  if (!r) return null;
  const parts: string[] = [];
  let tone: "neg" | "pos" | "muted" = "muted";
  if (r.lab) {
    parts.push(
      `Backtest ${tf(r.minutes)}: ${r.lab.verdict} ${sr(r.lab.avg_r)} · ${r.lab.trades} trades`,
    );
    tone =
      r.lab.verdict === "promising"
        ? "pos"
        : r.lab.verdict === "losing"
          ? "neg"
          : "muted";
  } else if (r.tested) {
    parts.push(`Backtest ${tf(r.minutes)}: not run yet`);
  } else {
    parts.push("Backtested on 15m, 1h, 4h only");
  }
  if (r.paper?.closed)
    parts.push(`paper ${r.paper.closed} closed ${sr(r.paper.avg_r)}`);
  else if (r.paper) parts.push("paper: none closed yet");
  return { text: parts.join(" · "), tone };
}

/** The timeframes the layer works on (the server reads up to 4h). */
export const smcMinutes = (m: number) => (m >= 1 && m <= 240 ? m : null);

/** How many of the newest marks of each kind keep their words; older ones are a bare mark. */
export const SMC_LABELLED = { events: 4, sweeps: 2, signals: 3 } as const;
/** Sweeps of the same side this many chart bars apart or closer are drawn once. */
const SWEEP_MERGE_BARS = 8;

/** Markers on the chart's bars: BOS / CHoCH where structure broke, $ where liquidity was swept,
 * and the SMC buy / sell signals (score out of 3). Kept readable: short words, only the newest
 * few of each kind are labelled (older ones stay as a bare mark), and a run of sweeps of the
 * same side is one mark. */
export function smcMarkers(
  d: SmcData | undefined,
  chartMinutes: number,
): SeriesMarker<Time>[] {
  if (!d) return [];
  const span = chartMinutes * 60;
  // the chart's bars start from midnight UTC (a 7m bar is not on the epoch grid)
  const at = (t: number) => bucketStart(t, chartMinutes) as UTCTimestamp;
  const out: SeriesMarker<Time>[] = [];
  d.events.forEach((e, i) => {
    const up = e.side === "up";
    const recent = i >= d.events.length - SMC_LABELLED.events;
    const choch = e.kind === "CHoCH";
    out.push({
      time: at(e.time),
      position: up ? "aboveBar" : "belowBar",
      shape: "square",
      color: choch ? "#a855f7" : "#64748b",
      size: recent || choch ? 0.6 : 0.4,
      text: recent ? `${e.kind}${up ? "↑" : "↓"}` : "",
    });
  });
  const sweeps: SmcData["sweeps"] = [];
  for (const s of d.sweeps) {
    const prev = sweeps[sweeps.length - 1];
    if (
      prev &&
      prev.side === s.side &&
      s.time - prev.time <= SWEEP_MERGE_BARS * span
    )
      continue;
    sweeps.push(s);
  }
  sweeps.forEach((s, i) => {
    const up = s.side === "up"; // the lows were swept: bullish
    out.push({
      time: at(s.time),
      position: up ? "belowBar" : "aboveBar",
      shape: "circle",
      color: "#f59e0b",
      size: 0.5,
      text: i >= sweeps.length - SMC_LABELLED.sweeps ? "$" : "",
    });
  });
  d.signals.forEach((s, i) => {
    const buy = s.side === "buy";
    const recent = i >= d.signals.length - SMC_LABELLED.signals;
    out.push({
      time: at(s.time),
      position: buy ? "belowBar" : "aboveBar",
      shape: buy ? "arrowUp" : "arrowDown",
      color: buy ? "#0d9488" : "#db2777",
      size: recent ? 1.5 : 1,
      text: recent ? `${buy ? "BUY" : "SELL"} ${s.score}/${s.max}` : "",
    });
  });
  return out;
}

/** Price lines, kept few: the fair value gap the price is inside plus the nearest one above
 * and below (each named once, on its near edge, no axis tag), the middle of the swing range
 * (EQ), and the newest signal's entry, stop and 2R while it is fresh. */
export function smcLines(
  d: SmcData | undefined,
  nowS: number,
  freshS = 6 * 3600,
): PxLine[] {
  const out: PxLine[] = [];
  if (!d) return out;
  const px = d.price ?? 0;
  const above = d.gaps.filter((g) => g.btm > px).slice(0, 1);
  const below = d.gaps.filter((g) => g.top < px).slice(0, 1);
  const inside = d.gaps.filter((g) => g.btm <= px && px <= g.top);
  for (const g of [...inside, ...above, ...below]) {
    const up = g.side === "up";
    const color = up ? "#14b8a6" : "#f472b6";
    const name = up ? "FVG↑" : "FVG↓";
    const nearTop = g.top < px; // a gap below the price: its top is the edge met first
    out.push(
      {
        price: g.top,
        title: nearTop ? name : "",
        color,
        dotted: true,
        axis: false,
      },
      {
        price: g.btm,
        title: nearTop ? "" : name,
        color,
        dotted: true,
        axis: false,
      },
    );
  }
  if (d.range)
    out.push({
      price: d.range.eq,
      title: "EQ",
      color: "#94a3b8",
      dotted: true,
      axis: false,
    });
  const last = d.signals[d.signals.length - 1];
  if (last && nowS - last.close_time <= freshS) {
    const buy = last.side === "buy";
    out.push(
      {
        price: last.entry,
        title: buy ? "SMC BUY" : "SMC SELL",
        color: buy ? "#0d9488" : "#db2777",
      },
      { price: last.stop, title: "SMC stop", color: "#dc2626" },
      {
        price: last.target_2r,
        title: "SMC 2R",
        color: "#16a34a",
        dotted: true,
      },
    );
  }
  return out;
}

/** One line for the order card and Jarvis: why the SMC signal fired. */
export function smcWhy(s: SmcSignal): string {
  return `${s.score}/${s.max}: ${s.why}`;
}

/** The smart money words on the chart, for the chart's ? Guide (and the same as Jarvis's
 * smc_glossary playbook): [short, full name, what it is, how to use it]. */
export const SMC_GUIDE: readonly (readonly [string, string, string, string])[] =
  [
    [
      "Swing high / low",
      "Swing point",
      "A candle higher (lower) than the 3 on each side; known 3 candles later",
      "The levels structure is measured from",
    ],
    [
      "Structure ↑ / ↓",
      "Market structure",
      "Higher highs and higher lows (up) or lower highs and lower lows (down)",
      "Trade with it; SMC signals only go its way",
    ],
    [
      "BOS",
      "Break of structure",
      "A close through the last swing in the trend's direction",
      "The trend goes on: look for pullbacks to join it",
    ],
    [
      "CHoCH",
      "Change of character",
      "A close through the last swing against the trend",
      "The trend may be turning: a warning (tighten stops), not an entry; many fail",
    ],
    [
      "FVG",
      "Fair value gap",
      "3 candles where the 1st and 3rd don't overlap: price moved too fast (dotted teal = bullish, pink = bearish)",
      "Price often comes back into it; SMC signals enter there",
    ],
    [
      "$ swept",
      "Liquidity sweep",
      "A wick through a swing high / low that closes back inside: the stops there were taken",
      "Often comes before a move the other way",
    ],
    [
      "Liquidity",
      "Resting stops",
      "Stop-losses sitting above highs and below lows",
      "Where sweeps happen; keep your own stop away from the obvious spot",
    ],
    [
      "Premium / Discount",
      "Range halves",
      "Above / below the middle of the latest swing range (grey dotted line)",
      "Buy in the discount half, sell in the premium half",
    ],
    [
      "OB",
      "Order block",
      "The last opposite candle before a strong move: the chart's supply (orange) / demand (blue) zones",
      "Supply rejects in a downtrend, demand holds in an uptrend (zone table above)",
    ],
    [
      "SMC BUY / SELL n/3",
      "Smart money signal",
      "With the structure, price dips into an open gap and closes back out; +1 in discount / premium, +1 after a sweep",
      "Entry, stop under the gap, 2R target. Backtest: losing after fees on its own; use as context",
    ],
  ] as const;
