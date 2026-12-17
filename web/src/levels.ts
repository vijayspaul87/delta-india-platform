/** Price levels near the mark for the full-screen chart's trading panel: FRVP POCs and yellow
 * gaps, supply / demand zones and the value area (VAH / POC / VAL). Pure, so it is tested. */

export type LevelKind = "poc" | "gap" | "supply" | "demand" | "va";

export interface Level {
  price: number;
  label: string;
  kind: LevelKind;
}

export interface FrvpLevels {
  name: string;
  poc: number;
  gaps: { lo: number; hi: number }[];
}

export interface ZoneLevels {
  side: "bull" | "bear";
  top: number;
  btm: number;
  breaker?: boolean; // closed through: a broken demand is now supply, and the other way round
}

export function collectLevels(
  frvps: FrvpLevels[],
  zones: ZoneLevels[],
  va: { vah: number; poc: number; val: number } | null | undefined,
): Level[] {
  const out: Level[] = [];
  for (const f of frvps) {
    out.push({ price: f.poc, label: `${f.name} POC`, kind: "poc" });
    for (const g of f.gaps) {
      out.push({ price: g.hi, label: `${f.name} gap top`, kind: "gap" });
      out.push({ price: g.lo, label: `${f.name} gap bottom`, kind: "gap" });
    }
  }
  for (const z of zones) {
    const kind = (z.side === "bear") !== !!z.breaker ? "supply" : "demand";
    const name = kind === "supply" ? "Supply" : "Demand";
    out.push({ price: z.top, label: `${name} top`, kind });
    out.push({ price: z.btm, label: `${name} bottom`, kind });
  }
  if (va) {
    out.push({ price: va.vah, label: "VAH", kind: "va" });
    out.push({ price: va.poc, label: "VA POC", kind: "va" });
    out.push({ price: va.val, label: "VAL", kind: "va" });
  }
  return out.filter((l) => Number.isFinite(l.price) && l.price > 0);
}

/** The `n` nearest levels above and below `mark`, nearest first; levels within `merge` of a
 * nearer one are folded into it (their labels joined), so one price shows once. */
export function nearestLevels(
  levels: Level[],
  mark: number,
  n = 4,
  merge = 0,
): { above: Level[]; below: Level[] } {
  const pick = (side: Level[]) => {
    const sorted = [...side].sort(
      (a, b) => Math.abs(a.price - mark) - Math.abs(b.price - mark),
    );
    const out: Level[] = [];
    for (const l of sorted) {
      const near = out.find((o) => Math.abs(o.price - l.price) <= merge);
      if (near) {
        if (!near.label.split(" · ").includes(l.label)) near.label += ` · ${l.label}`;
        continue;
      }
      if (out.length >= n) break;
      out.push({ ...l });
    }
    return out;
  };
  return {
    above: pick(levels.filter((l) => l.price > mark)),
    below: pick(levels.filter((l) => l.price <= mark)),
  };
}

/** Lots to trade so that hitting a stop `slPts` away loses about `riskUsd`: at least 1. */
export function lotsForRisk(riskUsd: number, slPts: number, contractValue: number): number {
  if (!(riskUsd > 0) || !(slPts > 0) || !(contractValue > 0)) return 1;
  return Math.max(1, Math.floor(riskUsd / (slPts * contractValue) + 1e-9));
}

/** Today's loss against the daily cap (Risk's rule: equity at the UTC day start minus equity
 * now; the cap is daily_loss_pct of the day-start equity when set, otherwise max_daily_loss). */
export function dailyLoss(
  equityStart: number | null,
  equityNow: number | null,
  maxDailyLoss: number | null,
  dailyLossPct: number | null,
): { used: number; cap: number; left: number; close: boolean } | null {
  if (equityStart === null || equityNow === null) return null;
  const cap =
    dailyLossPct !== null && dailyLossPct > 0
      ? (equityStart * dailyLossPct) / 100
      : maxDailyLoss;
  if (cap === null || !(cap > 0)) return null;
  const used = Math.max(0, equityStart - equityNow);
  const left = Math.max(0, cap - used);
  return { used, cap, left, close: left <= cap * 0.25 };
}

export interface LevelIdea {
  side: "long" | "short";
  sl: Level;
  tp: Level;
  slPts: number;
  tpPts: number;
  /** reward / risk: tpPts / slPts */
  rr: number;
}

/** Trade ideas from the nearest levels (nearest first, as `nearestLevels` gives them): a long
 * stops at the nearest support and targets the first resistance that pays at least `minRR`
 * (else the nearest); a short the other way round. Ideas only: the trader decides. */
export function levelIdeas(
  above: Level[],
  below: Level[],
  mark: number,
  minRR = 1.5,
): LevelIdea[] {
  const make = (side: "long" | "short", stops: Level[], targets: Level[]) => {
    const sl = stops[0];
    const first = targets[0];
    if (!sl || !first) return null;
    const slPts = Math.abs(mark - sl.price);
    if (!(slPts > 0)) return null;
    const pts = (t: Level) => Math.abs(t.price - mark);
    const tp = targets.find((t) => pts(t) / slPts >= minRR) ?? first;
    const tpPts = pts(tp);
    return { side, sl, tp, slPts, tpPts, rr: Math.round((tpPts / slPts) * 100) / 100 };
  };
  return [make("long", below, above), make("short", above, below)].filter(
    (x): x is LevelIdea => x !== null,
  );
}

export interface SignalLike {
  time: number;
  side: "buy" | "sell";
  entry: number;
  stop: number;
  target_2r: number;
  status?: string;
}

/** The newest trade signal ("idea", "confluence" or "frvp") no older than `maxAgeS`, with its stop and
 * 2R target as distances from `mark`; `live` is false once price is past the stop or target. */
export function freshSignal<T extends SignalLike>(
  signals: T[],
  mark: number,
  nowS: number,
  maxAgeS = 2 * 3600,
): { sig: T; slPts: number; tpPts: number; live: boolean; ageS: number } | null {
  const sig = [...signals]
    .filter((s) => ["idea", "confluence", "frvp"].includes(s.status ?? "idea"))
    .sort((a, b) => b.time - a.time)[0];
  if (!sig || nowS - sig.time > maxAgeS) return null;
  const buy = sig.side === "buy";
  const slPts = buy ? mark - sig.stop : sig.stop - mark;
  const tpPts = buy ? sig.target_2r - mark : mark - sig.target_2r;
  return { sig, slPts, tpPts, live: slPts > 0 && tpPts > 0, ageS: Math.max(0, nowS - sig.time) };
}
