import { useState } from "react";
import { fmt, pnlClass, signed, time } from "../format";
import { useQuery } from "../hooks";
import { Empty, ErrorText } from "./ui";

interface Side {
  trades: number;
  wins: number;
  total_r: number;
  avg_r: number;
}

export interface Duel {
  trade_key: string;
  symbol: string;
  side: "buy" | "sell";
  you_r: number;
  app_r: number;
  winner: "you" | "app" | "tie";
  created_at: string;
  reason: string;
}

export interface Board {
  days: number;
  app: Side;
  you: Side;
  leader: "app" | "you" | "tie" | "too early";
  min_trades: number;
  unscored: number;
  duels: Duel[];
}

/** Who leads, in words; no winner until both sides have enough graded trades. */
export function leaderText(b: Board): string {
  if (b.leader === "too early")
    return `Too early to call: each side needs ${b.min_trades} graded trades (the app has ${b.app.trades}, you have ${b.you.trades})`;
  if (b.leader === "tie") return "A tie so far";
  const gap = fmt(Math.abs(b.app.avg_r - b.you.avg_r));
  return b.leader === "you" ? `You lead by ${gap}R per trade` : `The app leads by ${gap}R per trade`;
}

const WINNER = { you: "✅ You", app: "❌ App", tie: "🤝 Tie" } as const;

/** The app's graded calls against your closed trades, in R before Delta's fees. */
export function Challenge() {
  const [days, setDays] = useState(30);
  const [lost, setLost] = useState(false);
  const q = useQuery<Board>(`/stats/challenge?days=${days}`);
  const b = q.data;
  const duels = (b?.duels ?? []).filter((d) => !lost || d.winner === "app");
  return (
    <div data-testid="challenge">
      <div className="row">
        <label className="inline">
          Period{" "}
          <select aria-label="Challenge period" value={days} onChange={(e) => setDays(Number(e.target.value))}>
            <option value={7}>7 days</option>
            <option value={30}>30 days</option>
            <option value={90}>90 days</option>
          </select>
        </label>
        <span className="muted small">
          The app's graded calls against your own closed trades, in R (profit or loss divided by the planned risk),
          before Delta's fees.
        </span>
      </div>
      <ErrorText error={q.error} />
      {b && (
        <>
          <p data-testid="challenge-leader">
            <b>{leaderText(b)}</b>
          </p>
          <div className="scroll">
            <table data-testid="challenge-score">
              <thead>
                <tr>
                  <th></th>
                  <th className="num">Trades</th>
                  <th className="num">Won</th>
                  <th className="num">Total R</th>
                  <th className="num">R per trade</th>
                </tr>
              </thead>
              <tbody>
                {(
                  [
                    ["The app", b.app],
                    ["You", b.you],
                  ] as const
                ).map(([name, s]) => (
                  <tr key={name}>
                    <td>{name}</td>
                    <td className="num">{s.trades}</td>
                    <td className="num">{s.wins}</td>
                    <td className={`num ${pnlClass(s.total_r)}`}>{signed(s.total_r)}</td>
                    <td className={`num ${pnlClass(s.avg_r)}`}>{signed(s.avg_r)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {b.unscored > 0 && (
            <p className="muted small">
              {b.unscored} of your trades had no planned stop, so they have no R and are not scored.
            </p>
          )}
          <h4>Duels</h4>
          <label className="inline">
            <input type="checkbox" checked={lost} onChange={(e) => setLost(e.target.checked)} /> Only the ones I lost
          </label>
          {duels.length === 0 ? (
            <Empty>
              {lost && b.duels.length > 0
                ? "No lost duels in this period."
                : "No duels yet: one is made when you close a trade within an hour of the app's call on the same side."}
            </Empty>
          ) : (
            <div className="scroll">
              <table data-testid="challenge-duels">
                <thead>
                  <tr>
                    <th>When</th>
                    <th>Symbol</th>
                    <th>Side</th>
                    <th className="num">You</th>
                    <th className="num">App</th>
                    <th>Winner</th>
                    <th>Why</th>
                  </tr>
                </thead>
                <tbody>
                  {duels.map((d) => (
                    <tr key={d.trade_key}>
                      <td>{time(d.created_at)}</td>
                      <td>{d.symbol}</td>
                      <td>{d.side}</td>
                      <td className={`num ${pnlClass(d.you_r)}`}>{signed(d.you_r)}R</td>
                      <td className={`num ${pnlClass(d.app_r)}`}>{signed(d.app_r)}R</td>
                      <td>{WINNER[d.winner]}</td>
                      <td>{d.reason}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </div>
  );
}
