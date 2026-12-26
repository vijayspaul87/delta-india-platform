import { useState } from "react";
import { put, type Dec } from "../api";
import { fmt, price, time, signedUsd } from "../format";
import { useAction, useQuery } from "../hooks";
import { Link } from "../router";
import { STOPPED } from "../strategyNames";
import { Badge, Card, Empty, ErrorText, toast } from "./ui";

/** GET /bot/ideas (api/routes/bot.py). */
export interface Idea {
  ts: string;
  type: string; // the idea-type strategy: confluence, missed_near, ...
  symbol: string;
  side: "buy" | "sell";
  score: number | null;
  max: number | null;
  strong: boolean;
  entry: number;
  stop: number;
  target_2r: number;
  trend: string | null;
  why?: string | null;
  paper: {
    result: string;
    pnl_usd: Dec | null;
    r: number | null;
    exit_price: Dec | null;
  } | null;
}
interface IdeasResp {
  ideas: Idea[];
  strategies: Record<string, { state: string; paused: boolean }>;
  days: number;
}
type Stats = { closed: number; wins: number; total_pnl: Dec; open: number };

/** The idea types: strategy name, short label, what it is. */
export const IDEA_TYPES = [
  [
    "confluence",
    "Confluence",
    "Most of the chart's indicators agree on 30m (scored out of 8, 6+ sent)",
  ],
  [
    "confluence_strong",
    "Confluence STRONG",
    "8/8, or 7/8 with an OB idea or a retest (a subset of Confluence)",
  ],
  [
    "missed_near",
    "Near miss",
    "An OB zone rejection the strategy skipped (one rule failed)",
  ],
  [
    "missed_reversal",
    "Reversal",
    "A possible 30m trend reversal (change of character)",
  ],
  ["missed_retest", "Retest", "A missed idea's level came back and held"],
  [
    "missed_failed",
    "False break",
    "A reversal's level gave way: the old trend goes on",
  ],
  [
    "frvp_poc",
    "FRVP POC",
    "With the 4h trend, a pullback to the FRVP 1 POC rejected by a 7m candle",
  ],
  [
    "club_pullback",
    "Club: deep pullback",
    "A confluence idea with the 4h trend, after the 4h structure broke against it",
  ],
  [
    "confluence_wide",
    "Confluence with room",
    "The same idea with a stop 4 times as far away and a trailing exit: same dollars at risk, smaller size",
  ],
  [
    "conviction",
    "STRONG alerts",
    "The STRONG alerts sent to your phone, traded on paper: 2R target",
  ],
  [
    "smc_15m",
    "Smart money 15m",
    "Price dips into a fair value gap with the structure and closes back out (15m)",
  ],
  ["smc_60m", "Smart money 1h", "The same smart money rule on 1h candles"],
] as const;
const LABEL: Record<string, string> = Object.fromEntries(
  IDEA_TYPES.map(([n, l]) => [n, l]),
);

const usd = signedUsd;
const RESULT: Record<string, [string, string]> = {
  tp: ["ok", "target hit"],
  sl: ["critical", "stopped"],
  trail: ["ok", "trailed out"],
  closed: ["", "closed"],
  open: ["info", "open"],
};

/** Totals of the ideas listed: closed in paper, won, and R summed. */
export function ideaTotals(ideas: Idea[]) {
  const done = ideas.filter(
    (i) => i.paper && i.paper.result !== "open" && i.paper.r !== null,
  );
  const wins = done.filter((i) => (i.paper?.r ?? 0) > 0).length;
  const r = done.reduce((a, i) => a + (i.paper?.r ?? 0), 0);
  return {
    ideas: ideas.length,
    closed: done.length,
    wins,
    r: Math.round(r * 100) / 100,
  };
}

/** The ideas shown for a filter: one type, "strong" (STRONG confluence only) or all. */
export function filterIdeas(ideas: Idea[], f: string): Idea[] {
  if (f === "all") return ideas;
  if (f === "confluence_strong")
    return ideas.filter((i) => i.type === "confluence" && i.strong);
  return ideas.filter((i) => i.type === f);
}

/** Bot -> Ideas, below the scoreboard by idea type: each type's paper strategy (OFF / PAPER)
 * and the recent ideas with how each did as a paper trade. Ideas for manual orders; the
 * paper strategies only measure them, the bot never trades them for real. */
export function IdeasPanel({
  stats,
}: {
  stats?: Record<string, Stats | undefined>;
}) {
  const q = useQuery<IdeasResp>("/bot/ideas?days=14&limit=300", {
    pollMs: 60_000,
  });
  const a = useAction();
  const [filter, setFilter] = useState("all");
  const setMode = (name: string, on: boolean) =>
    a.run(async () => {
      await put(
        `/strategies/${name}/state`,
        on ? { state: "paper", paused: false } : { paused: true },
      );
      toast("ok", `${LABEL[name] ?? name}: ${on ? "PAPER" : "OFF"}`);
      q.reload();
    });
  const [showAll, setShowAll] = useState(false);
  const isStopped = (name: string) => STOPPED.includes(name) && !!q.data?.strategies[name]?.paused;
  const stopped = IDEA_TYPES.filter(([name]) => isStopped(name)).length;
  const all = q.data?.ideas ?? [];
  const ideas = filterIdeas(all, filter);
  const tot = ideaTotals(ideas);
  const days = q.data?.days ?? 14;
  const count = (f: string) => filterIdeas(all, f).length;
  return (
    <>
      <Card title="Idea types">
        <p className="small">
          Idea alerts (Mattermost and the chart&apos;s markers) are{" "}
          <b>ideas for your own orders</b>: the bot never trades them for real.
          Each type is also traded in <b>paper</b> (entry at the alert, its
          stop, a 2R target, fees in) so its record shows whether it is worth
          acting on. Judge a type after 20 closed trades.
        </p>
        <ErrorText error={q.error} />
        <div className="idea-types">
          {IDEA_TYPES.filter(([name]) => showAll || !isStopped(name)).map(([name, label, hint]) => {
            const st = q.data?.strategies[name];
            const on = !!st && !st.paused && st.state === "paper";
            const s = stats?.[name];
            return (
              <div
                key={name}
                className="idea-type"
                data-testid={`idea-${name}`}
              >
                <div className="idea-type-text">
                  <b>{label}</b>{" "}
                  <Badge kind={on ? "info" : ""}>{on ? "PAPER" : "OFF"}</Badge>
                  <div className="muted small">{hint}</div>
                  <div className="small">
                    {s && s.closed ? (
                      <>
                        {s.closed} closed · win{" "}
                        {Math.round((s.wins / s.closed) * 100)}% ·{" "}
                        <span
                          className={Number(s.total_pnl) >= 0 ? "pos" : "neg"}
                        >
                          {usd(s.total_pnl)}
                        </span>
                        {s.open ? ` · ${s.open} open` : ""}
                      </>
                    ) : (
                      <span className="muted">
                        no closed paper trades yet
                        {s?.open ? ` · ${s.open} open` : ""}
                      </span>
                    )}
                  </div>
                </div>
                <div className="idea-mode">
                  <button
                    type="button"
                    className={on ? "" : "primary"}
                    aria-pressed={!on}
                    aria-label={`${label} off`}
                    disabled={a.busy || !st}
                    onClick={() => void setMode(name, false)}
                  >
                    OFF
                  </button>
                  <button
                    type="button"
                    className={on ? "primary" : ""}
                    aria-pressed={on}
                    aria-label={`${label} paper`}
                    disabled={a.busy || !st}
                    onClick={() => void setMode(name, true)}
                  >
                    PAPER
                  </button>
                </div>
              </div>
            );
          })}
        </div>
        {stopped > 0 && (
          <p className="small muted">
            {stopped} types lost in the long tests and no longer trade on paper; their alerts still come.{" "}
            <button className="small" onClick={() => setShowAll((v) => !v)}>
              {showAll ? "Hide" : "Show"} stopped types
            </button>
          </p>
        )}
      </Card>
      <Card title={`Recent ideas (${days} days)`}>
        <div className="idea-filter" role="group" aria-label="Idea type">
          {[
            ["all", "All"] as const,
            ...IDEA_TYPES.filter(
              ([n]) => !n.startsWith("smc_") && n !== "club_pullback" && n !== "confluence_wide" && n !== "conviction",
            ).map(([n, l]) => [n, l] as const),
          ].map(([f, l]) => (
            <button
              key={f}
              type="button"
              className={filter === f ? "primary" : ""}
              aria-pressed={filter === f}
              onClick={() => setFilter(f)}
            >
              {l} <span className="muted">{count(f)}</span>
            </button>
          ))}
        </div>
        {ideas.length ? (
          <>
            <p className="small" data-testid="idea-totals">
              {tot.ideas} ideas · {tot.closed} closed in paper · {tot.wins} won
              ·{" "}
              <b className={tot.r >= 0 ? "pos" : "neg"}>
                {tot.r >= 0 ? "+" : ""}
                {fmt(tot.r, 2)}R
              </b>{" "}
              in total
            </p>
            <table className="idea-table">
              <thead>
                <tr>
                  <th>When</th>
                  <th>Type</th>
                  <th>Idea</th>
                  <th>Entry · SL · 2R</th>
                  <th>Paper</th>
                </tr>
              </thead>
              <tbody>
                {ideas.map((i) => {
                  const res = i.paper
                    ? (RESULT[i.paper.result] ?? ["", i.paper.result])
                    : null;
                  return (
                    <tr key={`${i.type}-${i.symbol}-${i.ts}`}>
                      <td className="small">{time(i.ts)}</td>
                      <td className="small" title={i.why ?? undefined}>
                        {LABEL[i.type] ?? i.type}
                        {i.score !== null && i.score !== undefined && (
                          <>
                            {" "}
                            {i.score}/{i.max ?? 8}
                          </>
                        )}
                        {i.strong && (
                          <span
                            className="conf-strong"
                            title="STRONG: 8/8, or 7/8 with an OB idea or a retest"
                          >
                            {" "}
                            ★
                          </span>
                        )}
                      </td>
                      <td>
                        <b className={i.side === "buy" ? "pos" : "neg"}>
                          {i.side === "buy" ? "BUY" : "SELL"}
                        </b>{" "}
                        <Link to={`/chart/${encodeURIComponent(i.symbol)}`}>
                          {i.symbol}
                        </Link>
                        {i.trend && i.trend !== "none" && (
                          <span className="muted small"> · 4h {i.trend}</span>
                        )}
                      </td>
                      <td className="small">
                        {price(String(i.entry))} ·{" "}
                        <span className="neg">{price(String(i.stop))}</span> ·{" "}
                        <span className="pos">
                          {price(String(i.target_2r))}
                        </span>
                      </td>
                      <td className="small">
                        {res ? (
                          <>
                            <Badge kind={res[0]}>{res[1]}</Badge>
                            {i.paper && i.paper.result !== "open" && (
                              <>
                                {" "}
                                <span
                                  className={
                                    Number(i.paper.pnl_usd) >= 0 ? "pos" : "neg"
                                  }
                                >
                                  {i.paper.r !== null
                                    ? `${i.paper.r >= 0 ? "+" : ""}${fmt(i.paper.r, 2)}R`
                                    : usd(i.paper.pnl_usd)}
                                </span>
                              </>
                            )}
                          </>
                        ) : (
                          <span
                            className="muted"
                            title="Not traded in paper: the type was off, or a trade on that symbol was still open"
                          >
                            not traded
                          </span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </>
        ) : (
          <Empty>No ideas of this type in the last {days} days.</Empty>
        )}
      </Card>
    </>
  );
}
