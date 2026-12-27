import { useState } from "react";
import { isIdeaStrategy, strategyLabel } from "../strategyNames";
import { useQuery } from "../hooks";
import { Link } from "../router";
import { Badge, Card, Empty, ErrorText, Tabs } from "./ui";
import { signedUsd } from "../format";

/** One symbol a strategy traded in the period: its part of the result, and its open trade. */
export interface LeaderSymbol {
  symbol: string;
  trades: number;
  r: number;
  usd: number;
  open: { side: "buy" | "sell"; size: number; entry: number } | null;
  waiting: boolean;
}

export interface LeaderRow {
  rank: number;
  strategy: string;
  trades: number;
  wins: number;
  win_rate: number | null;
  avg_r: number | null;
  total_r: number;
  net_usd: number;
  open: number;
  waiting: number;
  open_r: number;
  open_usd: number;
  live_r: number;
  live_usd: number;
  symbols: LeaderSymbol[];
}

export interface Leaderboard {
  mode: "paper" | "live";
  period: string;
  since: string;
  rows: LeaderRow[];
}

const MODES = [
  ["paper", "Paper"],
  ["live", "Live"],
] as const;
const PERIODS = [
  ["today", "Today"],
  ["7d", "7 days"],
  ["30d", "30 days"],
  ["all", "All"],
] as const;

export const rTxt = (v: number | null | undefined) =>
  v == null ? "—" : `${v >= 0 ? "+" : "−"}${Math.abs(v).toFixed(2)}R`;
export const usdTxt = signedUsd;
const cls = (v: number | null | undefined) => (!v ? "" : v > 0 ? "pos" : "neg");

/** The size every paper result is shown at (engine/db/migrations/0080_paper_shown.sql). */
export const PAPER_SIZE =
  "Paper P&L is always at one size: BTC 1,000 lots ($1 for each $1 move), gold 10,000 lots ($10 for each $1 move).";

/** Who is in the lead: the leader by R so far, if anyone is up. */
export function leader(rows: LeaderRow[]): LeaderRow | null {
  const top = rows[0];
  return top && top.live_r > 0 ? top : null;
}

/** Live table of the bot and the strategies (closed + open trades), refreshed every 10 s. */
const GROUPS = [
  ["strategies", "By strategy"],
  ["ideas", "By idea type"],
] as const;

export function BotLeaderboard({
  compact = false,
  initialGroup = "strategies",
}: {
  compact?: boolean;
  initialGroup?: (typeof GROUPS)[number][0];
}) {
  const [mode, setMode] = useState<"paper" | "live">("paper");
  // the strategies, or the idea types paper-traded to measure them (their own board)
  const [group, setGroup] = useState<(typeof GROUPS)[number][0]>(initialGroup);
  const [period, setPeriod] = useState<(typeof PERIODS)[number][0]>("today");
  const q = useQuery<Leaderboard>(
    `/bot/leaderboard?mode=${mode}&period=${period}`,
    { pollMs: 10_000 },
  );
  const rows = (q.data?.rows ?? [])
    .filter((x) => isIdeaStrategy(x.strategy) === (group === "ideas"))
    .map((x, i) => ({ ...x, rank: i + 1 }));
  const top = leader(rows);
  return (
    <Card
      title={compact ? "Bot leaderboard (live)" : "Leaderboard (live)"}
      stacked
      actions={
        <>
          <Tabs tabs={GROUPS} value={group} onChange={setGroup} />
          <Tabs tabs={MODES} value={mode} onChange={setMode} />
          <Tabs tabs={PERIODS} value={period} onChange={setPeriod} />
          {compact && <Link to="/bot">Bot →</Link>}
        </>
      }
    >
      <ErrorText error={q.error} />
      {top && (
        <p className="small" data-testid="leader">
          🏆 <b>{strategyLabel(top.strategy)}</b> leads with{" "}
          <b className="pos">{rTxt(top.live_r)}</b> ({usdTxt(top.live_usd)})
          {top.open ? " incl. its open trade" : ""}
        </p>
      )}
      {rows.length ? (
        <div className="scroll">
          <table data-testid="bot-leaderboard">
            <thead>
              <tr>
                <th>#</th>
                <th>Strategy</th>
                <th>Symbol</th>
                <th>R so far</th>
                <th>P&amp;L</th>
                <th>Closed</th>
                <th>Win</th>
                <th>R / trade</th>
                <th>Open now</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((x) => (
                <tr
                  key={x.strategy}
                  className={top && x.rank === 1 ? "selected" : undefined}
                >
                  <td>{x.rank === 1 && top ? "🏆" : x.rank}</td>
                  <td>
                    <b>{strategyLabel(x.strategy)}</b>
                  </td>
                  <td data-testid="leader-symbols">
                    <div>
                      {x.symbols.map((s) => (
                        <div key={s.symbol} className="lb-sym">
                          <b>{s.symbol}</b>
                          {s.open && (
                            <span
                              className={s.open.side === "buy" ? "pos" : "neg"}
                            >
                              {s.open.side === "buy" ? "LONG" : "SHORT"}
                            </span>
                          )}
                          {x.symbols.length > 1 && (
                            <span className={cls(s.usd)}>{usdTxt(s.usd)}</span>
                          )}
                        </div>
                      ))}
                    </div>
                  </td>
                  <td className={cls(x.live_r)}>
                    <b>{rTxt(x.live_r)}</b>
                  </td>
                  <td className={cls(x.live_usd)}>{usdTxt(x.live_usd)}</td>
                  <td>{x.trades}</td>
                  <td>{x.win_rate == null ? "—" : `${x.win_rate}%`}</td>
                  <td className={cls(x.avg_r)}>{rTxt(x.avg_r)}</td>
                  <td>
                    {x.open ? (
                      <span className={cls(x.open_r)}>
                        <Badge kind="info">OPEN</Badge> {rTxt(x.open_r)}
                      </span>
                    ) : x.waiting ? (
                      <span className="muted">limit waiting</span>
                    ) : (
                      <span className="muted">—</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <Empty>
          {q.loading
            ? "Loading…"
            : `No ${mode} bot or strategy trades ${period === "today" ? "today" : "in this period"} yet.`}
        </Empty>
      )}
      {mode === "paper" && rows.length > 0 && (
        <p className="muted small" data-testid="paper-size">
          {PAPER_SIZE}
        </p>
      )}
      {!compact && (
        <p className="muted small">
          R so far = closed trades plus open ones at the current price (P&amp;L
          ÷ planned risk, fees in). Today starts at 00:00 IST. Paper takes every
          trade it can; live keeps its limits.
        </p>
      )}
    </Card>
  );
}
