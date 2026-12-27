import { useState } from "react";
import { price, signedUsd, time } from "../format";
import { useQuery } from "../hooks";
import { bestAndWorst, headline, rText, WOULD, type Missed } from "../missedIdeas";
import { Link } from "../router";
import type { Idea } from "./IdeasPanel";
import { RoomLine } from "./RoomLine";
import { Card, Empty, OldRows, Tabs } from "./ui";

const PERIODS = [
  ["1", "24 hours"],
  ["7", "7 days"],
  ["30", "30 days"],
] as const;
const cls = (v: number) => (v >= 0 ? "pos" : "neg");

/** Dashboard: the ideas nobody took at a glance, in dollars (R small beside them). The whole table is on Bot -> Ideas. */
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
              <b className={cls(m.total.pnl_usd)}>{signedUsd(m.total.pnl_usd)}</b>
              <span className="small muted">
                {rText(m.total.total_r)} · {m.total.closed} trade{m.total.closed === 1 ? "" : "s"}
              </span>
            </div>
            <div>
              <span className="small muted">One at a time</span>
              <b className={cls(one.pnl_usd)}>{signedUsd(one.pnl_usd)}</b>
              <span className="small muted">
                {rText(one.total_r)} · {one.trades} trade{one.trades === 1 ? "" : "s"}
              </span>
            </div>
          </div>
        )}
        {m && <RoomLine g={m.total} />}
        {best && (
          <p className="small">
            Best type: <b>{best.label}</b> <span className={cls(best.pnl_usd)}>{signedUsd(best.pnl_usd)}</span>
            {worst && (
              <>
                {" "}
                · worst: <b>{worst.label}</b>{" "}
                <span className={cls(worst.pnl_usd)}>{signedUsd(worst.pnl_usd)}</span>
              </>
            )}
          </p>
        )}
        {m && m.total.closed > 0 && (
          <p className="muted small">After fees, at 1,000 lots of BTC and 10,000 of gold.</p>
        )}
        {last.length > 0 && (
          <ul className="bot-recent">
            {last.map((i) => (
              <li key={`${i.type}-${i.symbol}-${i.ts}`}>
                <span className={i.side === "buy" ? "pos" : "neg"}>{i.side === "buy" ? "▲" : "▼"}</span>
                <span>
                  {i.side === "buy" ? "BUY" : "SELL"} {i.symbol} @ {price(String(i.entry))}{" "}
                  <span className="small muted">
                    {WOULD[i.would!.outcome][1]} ({rText(i.would!.r!)}) · {time(i.ts)}
                  </span>
                </span>
                <b className={cls(Number(i.would!.pnl_usd))}>{signedUsd(i.would!.pnl_usd)}</b>
              </li>
            ))}
          </ul>
        )}
      </div>
    </Card>
  );
}
