import { useEffect, useRef, useState } from "react";
import { type Odds, post } from "../api";

/** The server sends percentages (41.3 = 41.3%), not fractions. */
const pct = (n: number) => `${Math.round(n)}%`;

/** One line for the ticket: how this stop and target played out in past days at this hour. */
export function oddsText(o: Odds): string {
  const r = rText(o.avg_r);
  return (
    `${o.verdict} · target first ${pct(o.target_first)} · stop first ${pct(o.stop_first)}` +
    ` · still open ${pct(o.neither)} after ${o.hours} h · average ${r}`
  );
}

const rText = (v: number) => `${v >= 0 ? "+" : "\u2212"}${Math.abs(v).toFixed(2)}R`;

/** Reward : risk of the target vs the stop from the price the order fills at now. */
export function rrNowText(rr: string | number | null | undefined): string | null {
  const n = Number(rr);
  if (rr === null || rr === undefined || !Number.isFinite(n)) return null;
  return `Reward : risk from the price now: 1 : ${n.toFixed(2)}`;
}

/** Time Machine (bootstrap of past days at this hour) and reward : risk for the plan on a
 * ticket. Shows nothing until entry, stop and target are all set; quiet when there is not
 * enough history. */
export function OddsLine({
  symbol,
  long,
  entry,
  stop,
  target,
  rrNow,
}: {
  symbol: string;
  long: boolean;
  entry: number | null | undefined;
  stop: number | null | undefined;
  target: number | null | undefined;
  rrNow?: string | number | null;
}) {
  const ok =
    !!symbol &&
    !!entry && !!stop && !!target &&
    (long ? stop < entry && entry < target : target < entry && entry < stop);
  const key = ok ? JSON.stringify({ symbol, side: long ? "buy" : "sell", entry, stop, target }) : null;
  // A market ticket's entry, stop and target follow every tick: ask at most every few
  // seconds with the latest plan and keep showing the last answer meanwhile.
  const [o, setO] = useState<Odds | null>(null);
  const latest = useRef<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const last = useRef(0);
  useEffect(() => {
    latest.current = key;
    if (!key || timer.current) return; // one ask pending: it takes the latest plan
    const wait = Math.max(800, last.current + 4000 - Date.now());
    timer.current = setTimeout(() => {
      timer.current = null;
      const k = latest.current;
      if (!k) return;
      last.current = Date.now();
      post<Odds>("/stats/odds", JSON.parse(k), { noStepUp: true })
        .then(setO)
        .catch(() => setO(null));
    }, wait);
  }, [key]);
  useEffect(
    () => () => {
      if (timer.current) clearTimeout(timer.current);
    },
    [],
  );
  const shown = ok ? o : null;
  const rr = rrNowText(rrNow);
  if (!shown && !rr) return null;
  return (
    <div className="odds-line small" data-testid="odds-line">
      {rr && <p className="muted">{rr}</p>}
      {shown && (
        <p title={shown.text}>
          <b>Time Machine:</b> {oddsText(shown)}
        </p>
      )}
    </div>
  );
}

export interface OddsBoth {
  hours: number;
  long: Odds;
  short: Odds;
}

/** One side, short: "target first 41% · avg −0.08R · leans to the stop". */
export function sideBrief(o: Odds): string {
  const v = o.verdict.startsWith("No real edge")
    ? "coin flip"
    : o.verdict.replace("toward the", "to the").toLowerCase();
  return `target first ${pct(o.target_first)} · avg ${rText(o.avg_r)} · ${v}`;
}

/** The side whose average R is better by a real margin (0.05R), else null. */
export function betterSide(b: OddsBoth): "long" | "short" | null {
  const d = b.long.avg_r - b.short.avg_r;
  if (Math.abs(d) < 0.05) return null;
  return d > 0 ? "long" : "short";
}

export interface BothPlan {
  symbol: string;
  slPts: number;
  tpPts: number;
}

/** A new ask only when the symbol changes or the stop / target distance moves by more than 5%.
 * Without a saved preset the card's stop is a % of the price, so it moves with every tick:
 * those small moves wait for the 30-second refresh. */
export function needsAsk(prev: BothPlan | null, next: BothPlan): boolean {
  if (!next.symbol || !(next.slPts > 0) || !(next.tpPts > 0)) return false;
  if (!prev || prev.symbol !== next.symbol) return true;
  const moved = (a: number, b: number) => Math.abs(b - a) > 0.05 * a;
  return moved(prev.slPts, next.slPts) || moved(prev.tpPts, next.tpPts);
}

/** The last answer per symbol, shared by every card (the chart page remounts its card, and
 * full-screen / multi-chart have their own): a fresh one for the same plan is reused. */
const lastBoth = new Map<string, { plan: BothPlan; at: number; v?: OddsBoth }>();
/** Every mounted card hears each answer (one ask serves them all). */
const heard = new Set<(symbol: string, v: OddsBoth | null) => void>();

/** How long until the next ask for `plan`: now-ish (800 ms) unless a shared answer for the same
 * plan is younger than `everyMs`. */
export function firstAskIn(
  cached: { plan: BothPlan; at: number } | undefined,
  plan: BothPlan,
  everyMs: number,
  now = Date.now(),
): number {
  if (!cached || needsAsk(cached.plan, plan)) return 800;
  return Math.max(800, cached.at + everyMs - now);
}

/** The chart's order card: the stop / target distances as a long and as a short from the price
 * now, before a side is picked. Asks when the plan changes (needsAsk, after a short pause) and
 * otherwise every 30 s while the page is visible, with the latest price and distances: each
 * ask replays 20,000 paths on the server. */
const ODDS_OPEN_KEY = "ta.co.oddsOpen";

export function OddsBothLine({
  symbol,
  mark,
  slPts,
  tpPts,
  everyMs = 30_000,
}: {
  symbol: string;
  mark: number | null | undefined;
  slPts: number;
  tpPts: number;
  everyMs?: number;
}) {
  // the plan the asks are for; replaced (during render, React's derived-state pattern) only
  // when needsAsk says so. No price yet: no plan, no ask.
  const [plan, setPlan] = useState<BothPlan | null>(null);
  const [open, setOpen] = useState(() => {
    try {
      return localStorage.getItem(ODDS_OPEN_KEY) === "1";
    } catch {
      return false;
    }
  });
  const setOpenSaved = (on: boolean) => {
    setOpen(on);
    try {
      localStorage.setItem(ODDS_OPEN_KEY, on ? "1" : "0");
    } catch {
      /* storage blocked */
    }
  };
  const cur = { symbol, slPts, tpPts };
  if (mark && needsAsk(plan, cur)) setPlan(cur);
  const [b, setB] = useState<{ symbol: string; v: OddsBoth } | null>(() => {
    const c = lastBoth.get(symbol);
    return c?.v && !needsAsk(c.plan, cur) ? { symbol, v: c.v } : null;
  });
  const now = useRef({ symbol, mark, slPts, tpPts });
  useEffect(() => {
    now.current = { symbol, mark, slPts, tpPts };
  });
  useEffect(() => {
    const on = (sym: string, v: OddsBoth | null) => {
      if (sym === now.current.symbol) setB(v ? { symbol: sym, v } : null);
    };
    heard.add(on);
    return () => {
      heard.delete(on);
    };
  }, []);
  useEffect(() => {
    if (!plan) return;
    const ask = () => {
      const c = now.current;
      if (!c.mark || !(c.slPts > 0) || !(c.tpPts > 0) || document.visibilityState === "hidden")
        return;
      // recorded when the ask starts: a card mounted meanwhile waits for this one
      const plan0 = { symbol: c.symbol, slPts: c.slPts, tpPts: c.tpPts };
      lastBoth.set(c.symbol, { plan: plan0, at: Date.now(), v: lastBoth.get(c.symbol)?.v });
      post<OddsBoth>(
        "/stats/odds/both",
        { symbol: c.symbol, entry: c.mark, stop_dist: c.slPts, target_dist: c.tpPts },
        { noStepUp: true },
      )
        .then((v) => {
          lastBoth.set(c.symbol, { plan: plan0, at: Date.now(), v });
          heard.forEach((f) => f(c.symbol, v));
        })
        .catch(() => {
          // e.g. not enough history yet: other cards wait for the next refresh too
          lastBoth.set(c.symbol, { plan: plan0, at: Date.now() });
          heard.forEach((f) => f(c.symbol, null));
        });
    };
    // then every `everyMs`, counted from the first ask
    let every: ReturnType<typeof setInterval> | undefined;
    const first = setTimeout(
      () => {
        ask();
        every = setInterval(ask, everyMs);
      },
      firstAskIn(lastBoth.get(plan.symbol), plan, everyMs),
    );
    return () => {
      clearTimeout(first);
      if (every) clearInterval(every);
    };
  }, [plan, everyMs]);
  const shown = b && b.symbol === symbol ? b.v : null;
  if (!shown) return null;
  const best = betterSide(shown);
  // one short chip; a click opens the full read beside it on the same line (the band never
  // grows taller over the chart), and the choice is remembered
  return (
    <div className={`co-odds small ${open ? "open" : ""}`} data-testid="co-odds">
      <button
        type="button"
        className="co-odds-chip"
        aria-expanded={open}
        aria-label={open ? "Hide the odds" : "Show the odds"}
        title="Time Machine: this stop and target replayed 10,000 times per side on the symbol's last 60 days at this time of day. A simulation, not a prediction."
        onClick={() => setOpenSaved(!open)}
      >
        <span className="muted">Odds {shown.hours}h</span>{" "}
        <b className={`pos ${best === "long" ? "co-odds-best" : ""}`}>L {pct(shown.long.target_first)}</b>{" "}
        <b className={`neg ${best === "short" ? "co-odds-best" : ""}`}>S {pct(shown.short.target_first)}</b>
        <span className="co-odds-caret" aria-hidden="true">{open ? "◂" : "▸"}</span>
      </button>
      {open && (
        <span className="co-odds-full" data-testid="co-odds-full">
          <span className={best === "long" ? "co-odds-best" : ""}>
            <b className="pos">Long</b> {sideBrief(shown.long)}
          </span>
          <span className={best === "short" ? "co-odds-best" : ""}>
            <b className="neg">Short</b> {sideBrief(shown.short)}
          </span>
        </span>
      )}
    </div>
  );
}
