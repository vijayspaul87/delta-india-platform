import { useState } from "react";
import { signedUsd } from "../format";
import { useQuery } from "../hooks";
import { rText } from "../missedIdeas";
import { Badge, Card, ErrorText } from "./ui";

export interface Version {
  key: string;
  what: string;
  own: boolean; // the bot's own exits: what the others are measured against
  in_use: boolean;
  avg_r: number;
  won: number;
  ideas: number;
  usd: number; // an idea, after fees
  gain_r: number;
  gain_usd: number;
  verdict: "own" | "early" | "luck" | "ahead" | "behind";
}
/** GET /review/scoreboard (engine/analysis/scoreboard.py). */
export interface Scoreboard {
  days: number;
  waiting: number;
  bots: {
    strategy: string;
    name: string;
    ideas: number;
    running: number;
    weeks: number;
    symbols: Record<string, number>;
    versions: Version[]; // best first
  }[];
}

const SURE: Record<Version["verdict"], [string, string]> = {
  own: ["info", "the bot's own"],
  early: ["", "too early"],
  luck: ["", "could be luck"],
  ahead: ["ok", "clearly ahead"],
  behind: ["error", "clearly behind"],
};
const TOP = 4;

const usd = (x: number) => signedUsd(Math.round(x)).replace(/\.00$/, "");
const color = (x: number) => (x > 0 ? "pos" : x < 0 ? "neg" : "");

function Bot({ b }: { b: Scoreboard["bots"][number] }) {
  const [all, setAll] = useState(false);
  const best = b.versions[0];
  // the best few, and always the bot's own to compare with
  const shown = b.versions.filter((v, i) => all || i < TOP || v.own);
  const more = b.versions.length > shown.length || all;
  return (
    <div data-testid={`scoreboard-${b.strategy}`}>
      <h4>{b.name}</h4>
      {!best ? (
        <p className="muted small">No ideas counted yet. Each new idea is added by itself.</p>
      ) : (
        <>
          <p className="small">
            {b.ideas} ideas over {b.weeks} {b.weeks === 1 ? "week" : "weeks"} (
            {Object.entries(b.symbols)
              .map(([s, n]) => `${s} ${n}`)
              .join(", ")}
            {b.running > 0 && `; ${b.running} still running`}).{" "}
            <b>
              {best.own || best.gain_r <= 0
                ? "The bot's own exits are ahead."
                : `Ahead now: ${best.what}, ${rText(best.gain_r)} an idea.`}
            </b>
          </p>
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th>Exit</th>
                  <th title="After fees; running ideas at the price now">An idea makes</th>
                  <th>Against its own</th>
                </tr>
              </thead>
              <tbody>
                {shown.map((v) => {
                  const [kind, label] = SURE[v.verdict];
                  return (
                    <tr key={v.key}>
                      <td>
                        <div>{v.own ? <b>{v.what}</b> : v.what}</div>
                        <Badge kind={kind}>{label}</Badge> {v.in_use && !v.own && <Badge kind="info">in use</Badge>}
                      </td>
                      <td className={color(v.avg_r)} title={`${v.won} of ${v.ideas} won`}>
                        {usd(v.usd)} <span className="muted">{rText(v.avg_r)}</span>
                      </td>
                      <td className={color(v.gain_r)}>{v.own ? "" : usd(v.gain_usd)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {more && (
            <button type="button" style={{ marginTop: 8 }} onClick={() => setAll(!all)}>
              {all ? "Show fewer" : `Show all ${b.versions.length}`}
            </button>
          )}
        </>
      )}
    </div>
  );
}

/** Weekly review: every idea replayed with each exit version, side by side. Measured only. */
export function ExitScoreboard() {
  const q = useQuery<Scoreboard>("/review/scoreboard", { pollMs: 300_000 });
  const b = q.data;
  return (
    <Card title="Exit scoreboard">
      <ErrorText error={q.error} />
      {b && (
        <>
          <p>Every idea replayed with each way of leaving, traded or not. New results after each 4-hour candle.</p>
          {b.bots.map((x) => (
            <Bot key={x.strategy} b={x} />
          ))}
          <p className="muted small">
            {b.waiting > 0 && `${b.waiting} ideas are waiting for their prices. `}
            Dollars at 1,000 BTC or 10,000 gold lots (a quarter of that with the 4x stop), after fees. This only measures: the leader changes often, and on old
            prices following it made less. Exits change only when new paper trades prove it.
          </p>
        </>
      )}
    </Card>
  );
}
