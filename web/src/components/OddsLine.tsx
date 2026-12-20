import { useEffect, useRef, useState } from "react";
import { type Odds, post } from "../api";

const pct = (n: number) => `${Math.round(n * 100)}%`;

/** One line for the ticket: how this stop and target played out in past days at this hour. */
export function oddsText(o: Odds): string {
  const r = `${o.avg_r >= 0 ? "+" : ""}${o.avg_r.toFixed(2)}R`;
  return (
    `${o.verdict} · target first ${pct(o.target_first)} · stop first ${pct(o.stop_first)}` +
    ` · still open ${pct(o.neither)} after ${o.hours} h · average ${r}`
  );
}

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
