import { useState } from "react";
import { put, type Dec } from "../api";
import { fmt, price, time, signedUsd } from "../format";
import { useAction, useQuery } from "../hooks";
import { Link } from "../router";
import { headline, rText, VERDICT, WOULD, type Missed, type Would } from "../missedIdeas";
import { Badge, Card, Empty, ErrorText, Tabs, toast } from "./ui";
import { PAPER_SIZE } from "./BotLeaderboard";
import { RoomLine } from "./RoomLine";
import { AlertLearning } from "./AlertLearning";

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
    strategy?: string;
    pnl_usd: Dec | null;
    r: number | null;
    exit_price: Dec | null;
  } | null;
  merged?: string | null; // the same call as another alert: not an idea of its own
  would?: Would | null; // what it would have made (null: not replayed yet)
}
interface IdeasResp {
  ideas: Idea[];
  strategies: Record<string, { state: string; paused: boolean }>;
  /** per symbol: is the month calm, in words */
  months?: Record<string, string>;
  days: number;
  missed: Missed;
}
type Stats = { closed: number; wins: number; total_pnl: Dec; open: number };

/** The kinds of idea alerts: name, short label, what it is. */
export const IDEA_TYPES = [
  ["confluence", "Confluence", "Most of the chart's indicators agree on 30m (scored out of 8, 6+ sent)"],
  ["confluence_strong", "PROBABLE", "8/8, or 7/8 with an OB idea or a retest (the best Confluence ideas; sent to your phone)"],
  ["missed_near", "Near miss", "An OB zone rejection the strategy skipped (one rule failed)"],
  ["missed_reversal", "Reversal", "A possible 30m trend reversal (change of character)"],
  ["missed_retest", "Retest", "A missed idea's level came back and held"],
  ["missed_failed", "False break", "A reversal's level gave way: the old trend goes on"],
  ["frvp_poc", "FRVP POC", "With the 4h trend, a pullback to the FRVP 1 POC rejected by a 7m candle"],
] as const;

/** The bots that trade ideas on paper by themselves. */
export const IDEA_BOTS = [
  [
    "confluence_wide",
    "Confluence with room",
    "Takes the Confluence ideas with a stop 4 times as far away and a trailing exit: same dollars at risk, smaller size",
  ],
  [
    "conviction_4h",
    "STRONG alerts",
    "The STRONG alerts sent to your phone (4h and 1h trend agree), traded on paper: stop from the 4h chart, then a trailing exit",
  ],
  [
    "conviction_calm",
    "STRONG, calm month",
    "The STRONG ideas, only while the last 28 days were quieter than usual for the past year. Did better on old prices, not proven",
  ],
] as const;
const LABEL: Record<string, string> = Object.fromEntries(
  [...IDEA_TYPES, ...IDEA_BOTS].map(([n, l]) => [n, l]),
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

/** The ideas shown for a filter: one type, "strong" (PROBABLE only) or all. */
export function filterIdeas(ideas: Idea[], f: string): Idea[] {
  if (f === "all") return ideas;
  if (f === "confluence_strong")
    return ideas.filter((i) => i.type === "confluence" && i.strong);
  return ideas.filter((i) => i.type === f);
}

const PERIODS = [
  ["7", "7 days"],
  ["14", "14 days"],
  ["30", "30 days"],
] as const;
const cls = (v: number) => (v >= 0 ? "pos" : "neg");

/** The ideas nobody took, added up by type: what they would have made. */
function MissedCard({
  m,
  days,
  setDays,
}: {
  m?: Missed;
  days: string;
  setDays: (d: (typeof PERIODS)[number][0]) => void;
}) {
  return (
    <Card
      title="If you had taken the missed ideas"
      stacked
      actions={
        <Tabs tabs={PERIODS} value={days as "14"} onChange={setDays} />
      }
    >
      <div className="idea-filter-wide" data-testid="missed-ideas">
        {m && <p>{headline(m)}</p>}
        {m && m.total.closed > 0 && (
          <>
            <div className="scroll">
              <table>
                <thead>
                  <tr>
                    <th>Ideas</th>
                    <th>Finished</th>
                    <th>Target</th>
                    <th>Stop</th>
                    <th>Total</th>
                    <th>Each</th>
                    <th>P&amp;L</th>
                    <th title="The same ideas with the stop 4 times as far, a quarter of the lots and a trailing exit; running ones at the price now">
                      With room
                    </th>
                    <th>Verdict</th>
                  </tr>
                </thead>
                <tbody>
                  {[m.total, ...m.groups].map((g) => (
                    <tr key={g.key} className={g.key === "all" ? "selected" : undefined}>
                      <td>
                        <b>{g.label}</b>
                      </td>
                      <td>
                        {g.closed} of {g.ideas}
                      </td>
                      <td>{g.target}</td>
                      <td>{g.stop}</td>
                      <td className={g.closed ? cls(g.total_r) : ""}>
                        <b>{g.closed ? rText(g.total_r) : "—"}</b>
                      </td>
                      <td className={g.avg_r === null ? "" : cls(g.avg_r)}>
                        {g.avg_r === null ? "—" : rText(g.avg_r)}
                      </td>
                      <td className={g.closed ? cls(g.pnl_usd) : ""}>
                        {g.closed ? usd(g.pnl_usd) : "—"}
                      </td>
                      <td className={g.room.ideas ? cls(g.room.pnl_usd) : ""}>
                        {g.room.ideas ? usd(g.room.pnl_usd) : "—"}
                      </td>
                      <td>
                        <Badge kind={VERDICT[g.verdict][0]}>{VERDICT[g.verdict][1]}</Badge>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="small" data-testid="missed-one">
              Many of these overlap. Holding one trade per symbol at a time:{" "}
              {m.one_at_a_time.trades} trade{m.one_at_a_time.trades === 1 ? "" : "s"},{" "}
              <b className={cls(m.one_at_a_time.total_r)}>
                {rText(m.one_at_a_time.total_r)}
              </b>{" "}
              ({usd(m.one_at_a_time.pnl_usd)}).
            </p>
            <RoomLine g={m.total} />
          </>
        )}
        <p className="muted small">
          Each idea is replayed on 1-minute prices from its alert: out at the
          stop, at 2R, or after {m?.hold_hours ?? 48} hours, with fees. Real
          trades do a little worse (slippage, acting late). A type gets a verdict
          from {m?.min_ideas ?? 20} finished ideas. {PAPER_SIZE}
        </p>
      </div>
    </Card>
  );
}

/** What one idea nobody took would have made. */
function WouldCell({ i }: { i: Idea }) {
  if (i.merged)
    return (
      <span className="muted" title={i.merged}>
        same as another alert
      </span>
    );
  const w = i.would;
  if (!w)
    return (
      <span className="muted" title="The replay runs every 10 minutes">
        not checked yet
      </span>
    );
  const [kind, label] = WOULD[w.outcome];
  return (
    <span
      title={
        w.best_r === null
          ? "Nobody took it"
          : `Nobody took it. The furthest it went the idea's way: ${rText(w.best_r)}`
      }
    >
      <Badge kind={kind}>{label}</Badge>
      {w.r !== null && w.pnl_usd !== null && (
        <span className={cls(w.r)}>
          {" "}
          {rText(w.r)} ({usd(w.pnl_usd)})
        </span>
      )}
      {w.room && (
        <span className="muted" title="Stop 4 times as far, a quarter of the lots, trailing">
          {" "}
          · with room{w.room.outcome === "open" ? ", so far" : ""}{" "}
          <span className={cls(w.room.r)}>{usd(w.room.pnl_usd)}</span>
        </span>
      )}
    </span>
  );
}

/** Bot -> Ideas: the paper bots that trade ideas (OFF / PAPER) and the recent ideas, with the
 * paper trade of the ones a bot took. Ideas are for manual orders: never traded for real. */
export function IdeasPanel({
  stats,
}: {
  stats?: Record<string, Stats | undefined>;
}) {
  const [period, setPeriod] = useState<(typeof PERIODS)[number][0]>("14");
  const q = useQuery<IdeasResp>(`/bot/ideas?days=${period}&limit=500`, {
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
  const all = q.data?.ideas ?? [];
  const ideas = filterIdeas(all, filter);
  const tot = ideaTotals(ideas);
  const days = q.data?.days ?? 14;
  const count = (f: string) => filterIdeas(all, f).length;
  return (
    <>
      <Card title="Paper bots on the ideas">
        <p className="small">
          Idea alerts (Mattermost and the chart&apos;s markers) are{" "}
          <b>ideas for your own orders</b>: no bot trades them for real. These
          bots trade some of them on <b>paper</b>, so their record shows whether
          they are worth acting on. Judge one after 20 closed trades.
        </p>
        <ErrorText error={q.error} />
        <div className="idea-types">
          {IDEA_BOTS.map(([name, label, hint]) => {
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
                  {name === "conviction_calm" &&
                    Object.entries(q.data?.months ?? {}).map(([sym, words]) => (
                      <div key={sym} className="small">
                        <b>{sym}</b> {words}
                      </div>
                    ))}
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
      </Card>
      <AlertLearning />
      <MissedCard m={q.data?.missed} days={period} setDays={setPeriod} />
      <Card title={`Recent ideas (${days} days)`}>
        <div className="idea-filter" role="group" aria-label="Idea type">
          {[
            ["all", "All"] as const,
            ...IDEA_TYPES.map(([n, l]) => [n, l] as const),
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
                  <th>Result</th>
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
                            title="PROBABLE: 8/8, or 7/8 with an OB idea or a retest"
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
                            <Badge kind={res[0]}>{res[1]}</Badge>{" "}
                            <span className="muted">on paper</span>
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
                          <WouldCell i={i} />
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
