import { put, type Dec } from "../api";
import { fmt, price, time } from "../format";
import { useAction, useQuery } from "../hooks";
import { BASE } from "../router";
import { Badge, Card, Empty, ErrorText, toast } from "./ui";

/** GET /bot/ideas (api/routes/bot.py). */
export interface ConfluenceIdea {
  ts: string;
  symbol: string;
  side: "buy" | "sell";
  score: number | null;
  max: number | null;
  strong: boolean;
  entry: number;
  stop: number;
  target_2r: number;
  trend: string | null;
  paper: {
    result: string;
    pnl_usd: Dec | null;
    r: number | null;
    exit_price: Dec | null;
  } | null;
}
interface IdeasResp {
  ideas: ConfluenceIdea[];
  strategies: Record<string, { state: string; paused: boolean }>;
  days: number;
}
type Stats = { closed: number; wins: number; total_pnl: Dec; open: number };

const STRATS = [
  ["confluence", "Confluence (score 6/8+)", "Every confluence idea"],
  ["confluence_strong", "Confluence STRONG", "8/8, or 7/8 with an OB idea or a retest"],
] as const;

const usd = (v: Dec | null | undefined) => {
  const n = Number(v ?? 0);
  return `${n >= 0 ? "+" : "−"}$${Math.abs(n).toFixed(2)}`;
};
const RESULT: Record<string, [string, string]> = {
  tp: ["ok", "target hit"],
  sl: ["critical", "stopped"],
  trail: ["ok", "trailed out"],
  closed: ["", "closed"],
  open: ["info", "open"],
};

/** Totals of the ideas listed: closed in paper, won, and R summed. */
export function ideaTotals(ideas: ConfluenceIdea[]) {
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

/** Bot -> Confluence: the 30m confluence ideas (probable BUY / SELL alerts) and how each did
 * as a paper trade. Ideas for manual orders; the two paper strategies only measure them. */
export function ConfluenceIdeas({
  stats,
}: {
  stats?: Record<string, Stats | undefined>;
}) {
  const q = useQuery<IdeasResp>("/bot/ideas?days=14", { pollMs: 60_000 });
  const a = useAction();
  const setMode = (name: string, on: boolean) =>
    a.run(async () => {
      await put(
        `/strategies/${name}/state`,
        on ? { state: "paper", paused: false } : { paused: true },
      );
      const label = name === "confluence" ? "Confluence" : "Confluence STRONG";
      toast("ok", `${label}: ${on ? "PAPER" : "OFF"}`);
      q.reload();
    });
  const ideas = q.data?.ideas ?? [];
  const tot = ideaTotals(ideas);
  const days = q.data?.days ?? 14;
  return (
    <>
      <Card title="Confluence ideas">
        <p className="small">
          A <b>confluence idea</b> is a probable BUY / SELL when most of the chart&apos;s
          indicators agree on 30m (the 4h trend, the 30m EMAs, structure, an order-block zone,
          the value area and more), scored out of 8. They arrive as Mattermost alerts (🎯) and ★
          markers on the chart. They are <b>ideas for your own orders</b>: the bot never trades
          them for real.
        </p>
        <p className="small muted">
          Each idea is also traded in <b>paper</b> (entry at the alert, its stop, a 2R target,
          fees in), so its record shows whether it is worth acting on. Judge after 20 closed.
        </p>
        <ErrorText error={q.error} />
        <div className="conf-strats">
          {STRATS.map(([name, label, hint]) => {
            const st = q.data?.strategies[name];
            const on = !!st && !st.paused && st.state === "paper";
            const s = stats?.[name];
            return (
              <div key={name} className="conf-strat" data-testid={`conf-${name}`}>
                <div>
                  <b>{label}</b>{" "}
                  <Badge kind={on ? "info" : ""}>{on ? "PAPER" : "OFF"}</Badge>
                  <div className="muted small">{hint}</div>
                  <div className="small">
                    {s && s.closed ? (
                      <>
                        {s.closed} closed · win {Math.round((s.wins / s.closed) * 100)}% ·{" "}
                        <span className={Number(s.total_pnl) >= 0 ? "pos" : "neg"}>
                          {usd(s.total_pnl)}
                        </span>
                        {s.open ? ` · ${s.open} open` : ""}
                      </>
                    ) : (
                      <span className="muted">
                        no closed paper trades yet{s?.open ? ` · ${s.open} open` : ""}
                      </span>
                    )}
                  </div>
                </div>
                <div className="conf-mode">
                  <button
                    type="button"
                    className={on ? "" : "primary"}
                    aria-pressed={!on}
                    disabled={a.busy || !st}
                    onClick={() => void setMode(name, false)}
                  >
                    OFF
                  </button>
                  <button
                    type="button"
                    className={on ? "primary" : ""}
                    aria-pressed={on}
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
      </Card>
      <Card title={`Recent confluence ideas (${days} days)`}>
        {ideas.length ? (
          <>
            <p className="small" data-testid="conf-totals">
              {tot.ideas} ideas · {tot.closed} closed in paper · {tot.wins} won ·{" "}
              <b className={tot.r >= 0 ? "pos" : "neg"}>
                {tot.r >= 0 ? "+" : ""}
                {fmt(tot.r, 2)}R
              </b>{" "}
              in total
            </p>
            <table className="conf-table">
              <thead>
                <tr>
                  <th>When</th>
                  <th>Idea</th>
                  <th>Score</th>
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
                    <tr key={`${i.symbol}-${i.ts}`}>
                      <td className="small">{time(i.ts)}</td>
                      <td>
                        <b className={i.side === "buy" ? "pos" : "neg"}>
                          {i.side === "buy" ? "BUY" : "SELL"}
                        </b>{" "}
                        <a href={`${BASE}/chart/${encodeURIComponent(i.symbol)}`}>{i.symbol}</a>
                        {i.trend && i.trend !== "none" && (
                          <span className="muted small"> · 4h {i.trend}</span>
                        )}
                      </td>
                      <td>
                        {i.score ?? "?"}/{i.max ?? 8}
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
                      <td className="small">
                        {price(String(i.entry))} ·{" "}
                        <span className="neg">{price(String(i.stop))}</span> ·{" "}
                        <span className="pos">{price(String(i.target_2r))}</span>
                      </td>
                      <td className="small">
                        {res ? (
                          <>
                            <Badge kind={res[0]}>{res[1]}</Badge>
                            {i.paper && i.paper.result !== "open" && (
                              <>
                                {" "}
                                <span className={Number(i.paper.pnl_usd) >= 0 ? "pos" : "neg"}>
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
                            title="Not traded in paper: the strategy was off, or a trade on that symbol was still open"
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
          <Empty>No confluence ideas in the last {days} days.</Empty>
        )}
      </Card>
    </>
  );
}
