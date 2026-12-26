import { useState } from "react";
import { pnlClass, signed, time } from "../format";
import { useQuery } from "../hooks";
import { Badge, Card, Empty, ErrorText } from "./ui";

/** engine/analysis/worstdrop.py: is it broken, or only unlucky? */
export interface DropCheck {
  ahead: number;
  usual_drop: number;
  bad_drop: number;
  red_pct: number;
  drop: number;
  verdict: "early" | "normal" | "broken";
}

export interface BookMember {
  strategy: string;
  name: string;
  on: boolean;
  why_off: string;
  in_book: boolean;
  trades: number;
  total_r: number;
  check?: DropCheck | null;
}

export interface Book {
  days: number;
  trades: number;
  wins: number;
  total_r: number;
  avg_r: number | null;
  min_trades: number;
  per_week: number;
  open: number;
  members: BookMember[];
  list: {
    id: number;
    symbol: string;
    side: string;
    name: string;
    filled_at: string;
    closed_at: string | null;
    r_mult: string | number | null;
  }[];
}

const r = (v: number) => <span className={pnlClass(v)}>{signed(v)}R</span>;

/** The paper strategies that held up on prices they were not tuned on, one position per symbol. */
export function QualityBook() {
  const [days, setDays] = useState(30);
  const q = useQuery<Book>(`/bot/quality?days=${days}`, { pollMs: 60_000 });
  const b = q.data;
  return (
    <Card
      title="Bots under test (paper)"
      actions={
        <select aria-label="Quality book period" value={days} onChange={(e) => setDays(Number(e.target.value))}>
          <option value={7}>7 days</option>
          <option value={30}>30 days</option>
          <option value={90}>90 days</option>
        </select>
      }
    >
      <ErrorText error={q.error} />
      {b && (
        <div data-testid="quality-book">
          <p>
            <b>{r(b.total_r)}</b> after fees · {b.trades} closed, {b.wins} won · {b.open} open ·{" "}
            {b.per_week} trades a week
          </p>
          <p className="small muted">
            {b.trades < b.min_trades
              ? `Too few trades to judge: ${b.trades} of ${b.min_trades}. `
              : ""}
            Few bots, tested well: these earned on bitcoin 2020 to 2023, none is proven. Expect 2 to 4 trades a week.
          </p>
          <ul className="small">
            {b.members.map((m) => (
              <li key={m.strategy}>
                {m.name} {m.on ? <Badge kind="ok">on</Badge> : <Badge>{m.why_off}</Badge>} {m.trades} trades,{" "}
                {r(m.total_r)}
                {m.in_book ? "" : " · watched, not in the book"}
                {m.check && (
                  <div className="muted">
                    {m.check.verdict === "broken" ? (
                      <Badge kind="critical">worse than bad luck: pause it</Badge>
                    ) : (
                      <>Worst drop {m.check.drop}R{m.check.verdict === "normal" ? ", normal for it" : ", too early to check"}.</>
                    )}{" "}
                    If it works, {m.check.ahead} trades often bring a drop of {m.check.usual_drop}R, rarely over{" "}
                    {m.check.bad_drop}R, and {m.check.red_pct}% of such runs still end in a loss.
                  </div>
                )}
              </li>
            ))}
          </ul>
          {b.list.length === 0 ? (
            <Empty>No trade in this period.</Empty>
          ) : (
            <ul className="small" data-testid="quality-trades">
              {b.list.slice(0, 10).map((t) => (
                <li key={t.id}>
                  {time(t.filled_at)} {t.symbol} {t.side === "buy" ? "long" : "short"} · {t.name}:{" "}
                  {t.closed_at === null ? "open" : t.r_mult === null ? "closed" : r(Number(t.r_mult))}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </Card>
  );
}
