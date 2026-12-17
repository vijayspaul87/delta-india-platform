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
