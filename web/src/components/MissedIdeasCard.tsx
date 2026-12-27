import { useState } from "react";
import { price, signedUsd, time } from "../format";
import { useQuery } from "../hooks";
import { bestAndWorst, headline, rText, WOULD, type Missed } from "../missedIdeas";
import { Link } from "../router";
import type { Idea } from "./IdeasPanel";
import { Card, Empty, OldRows, Tabs } from "./ui";

const PERIODS = [
  ["1", "24 hours"],
  ["7", "7 days"],
  ["30", "30 days"],
] as const;
const cls = (v: number) => (v >= 0 ? "pos" : "neg");

/** Dashboard: the ideas nobody took at a glance. The whole table is on Bot -> Ideas. */
export function MissedIdeasCard() {
  const [days, setDays] = useState<(typeof PERIODS)[number][0]>("7");
  const q = useQuery<{ ideas: Idea[]; missed: Missed }>(`/bot/ideas?days=${days}&limit=60`, {
    pollMs: 60_000,
  });
  const m = q.data?.missed;
  const { best, worst } = bestAndWorst(m);
  const one = m?.one_at_a_time;
  const last = (q.data?.ideas ?? [])
    .filter((i) => !i.paper && !i.merged && i.would && i.would.r !== null)
    .slice(0, 3);
  return (
    <Card
      title="Missed ideas"
      stacked
      actions={
        <>
          <Tabs tabs={PERIODS} value={days} onChange={setDays} />
          <Link to="/bot?tab=ideas">All ideas →</Link>
        </>
      }
    >
      <OldRows q={q} what="the missed ideas" />
      <div data-testid="missed-card">
        {m ? <p className="small">{headline(m)}</p> : <Empty>{q.loading ? "Loading…" : "No data yet."}</Empty>}
        {m && one && m.total.closed > 0 && (
          <div className="bot-tiles">
            <div>
              <span className="small muted">If you took them all</span>
              <b className={cls(m.total.total_r)}>{rText(m.total.total_r)}</b>
              <span className="small muted">{signedUsd(m.total.pnl_usd)}</span>
            </div>
            <div>
              <span className="small muted">One at a time</span>
              <b className={cls(one.total_r)}>{rText(one.total_r)}</b>
              <span className="small muted">
                {signedUsd(one.pnl_usd)} · {one.trades} trade{one.trades === 1 ? "" : "s"}
              </span>
            </div>
          </div>
        )}
        {best && (
          <p className="small">
            Best type: <b>{best.label}</b> <span className={cls(best.total_r)}>{rText(best.total_r)}</span>
            {worst && (
              <>
                {" "}
                · worst: <b>{worst.label}</b>{" "}
                <span className={cls(worst.total_r)}>{rText(worst.total_r)}</span>
              </>
            )}
          </p>
        )}
        {last.length > 0 && (
          <ul className="bot-recent">
            {last.map((i) => (
              <li key={`${i.type}-${i.symbol}-${i.ts}`}>
                <span className={i.side === "buy" ? "pos" : "neg"}>{i.side === "buy" ? "▲" : "▼"}</span>
                <span>
                  {i.side === "buy" ? "BUY" : "SELL"} {i.symbol} @ {price(String(i.entry))}{" "}
                  <span className="small muted">
                    {WOULD[i.would!.outcome][1]} · {time(i.ts)}
                  </span>
                </span>
                <b className={cls(i.would!.r!)}>{rText(i.would!.r!)}</b>
              </li>
            ))}
          </ul>
        )}
      </div>
    </Card>
  );
}
