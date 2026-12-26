/** Stats for the paper-trading journal (pure, tested): the numbers a trader judges a strategy
 * by, from the closed trades. */

export interface PaperTrade {
  key: string;
  id: number;
  strategy: string;
  symbol: string;
  side: "long" | "short";
  size: number;
  entry: string;
  exit_price: string | null;
  stop_loss: string;
  take_profit: string;
  risk_usd: string;
  pnl_usd: string | null;
  r_multiple: string | null;
  result: string | null;
  status: "open" | "closed";
  setup_id: string;
  entry_kind: string;
  opened_at: string;
  closed_at: string | null;
  duration_s: number;
  note: { note: string; tags: string[]; rating: number | null } | null;
}

export interface PaperStats {
  closed: number;
  open: number;
  wins: number;
  losses: number;
  winRate: number | null; // %
  net: number;
  avgR: number | null;
  avgWin: number | null;
  avgLoss: number | null; // negative
  profitFactor: number | null; // gross win / gross loss; Infinity with no losses
  expectancy: number | null; // net per closed trade
  maxDrawdown: number; // the deepest fall of the running total from its high, >= 0
  bestStreak: number;
  worstStreak: number;
  equity: { t: string; v: number }[]; // the running total, oldest first
}

const n = (v: string | number | null | undefined): number | null => {
  if (v === null || v === undefined || v === "") return null;
  const x = Number(v);
  return Number.isFinite(x) ? x : null;
};

export function paperStats(trades: PaperTrade[]): PaperStats {
  const closed = trades
    .filter((t) => t.status === "closed" && n(t.pnl_usd) !== null)
    .sort((a, b) => (a.closed_at ?? "").localeCompare(b.closed_at ?? ""));
  const pnls = closed.map((t) => n(t.pnl_usd)!);
  const wins = pnls.filter((p) => p > 0);
  const losses = pnls.filter((p) => p < 0);
  const grossWin = wins.reduce((a, b) => a + b, 0);
  const grossLoss = -losses.reduce((a, b) => a + b, 0);
  const net = grossWin - grossLoss;
  const rs = closed.map((t) => n(t.r_multiple)).filter((r): r is number => r !== null);
  let run = 0;
  let peak = 0;
  let dd = 0;
  let streak = 0;
  let best = 0;
  let worst = 0;
  const equity: { t: string; v: number }[] = [];
  closed.forEach((t, i) => {
    const p = pnls[i]!;
    run += p;
    peak = Math.max(peak, run);
    dd = Math.max(dd, peak - run);
    equity.push({ t: t.closed_at ?? t.opened_at, v: run });
    if (p > 0) streak = streak > 0 ? streak + 1 : 1;
    else if (p < 0) streak = streak < 0 ? streak - 1 : -1;
    best = Math.max(best, streak);
    worst = Math.min(worst, streak);
  });
  const avg = (xs: number[]) => (xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : null);
  return {
    closed: closed.length,
    open: trades.filter((t) => t.status === "open").length,
    wins: wins.length,
    losses: losses.length,
    winRate: closed.length ? (wins.length / closed.length) * 100 : null,
    net,
    avgR: avg(rs),
    avgWin: avg(wins),
    avgLoss: avg(losses),
    profitFactor: !closed.length ? null : grossLoss > 0 ? grossWin / grossLoss : grossWin > 0 ? Infinity : null,
    expectancy: closed.length ? net / closed.length : null,
    maxDrawdown: dd,
    bestStreak: best,
    worstStreak: -worst,
    equity,
  };
}

/** One row per group (strategy, side, ...), best net first. */
export function groupStats(
  trades: PaperTrade[],
  key: (t: PaperTrade) => string,
): { name: string; s: PaperStats }[] {
  const groups = new Map<string, PaperTrade[]>();
  for (const t of trades) {
    const k = key(t);
    groups.set(k, [...(groups.get(k) ?? []), t]);
  }
  return [...groups.entries()]
    .map(([name, ts]) => ({ name, s: paperStats(ts) }))
    .sort((a, b) => b.s.net - a.s.net);
}

/** "1.85", "∞" or "—". */
export function pfText(pf: number | null): string {
  if (pf === null) return "—";
  if (pf === Infinity) return "∞";
  return pf.toFixed(2);
}

/** The stored target only says "none" (a strategy whose stop follows the price instead). */
export function noTarget(entry: unknown, target: unknown): boolean {
  const e = Number(entry);
  const t = Number(target);
  return e > 0 && (t >= e * 5 || t <= e / 5);
}
