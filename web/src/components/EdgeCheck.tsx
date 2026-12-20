import { useQuery } from "../hooks";
import { Card } from "./ui";

interface Row {
  strategy: string;
  trades: number;
  recent_r: number | null;
  base_r: number | null;
  fading: boolean;
  enough: boolean;
  skipped: boolean;
  flagged: { flagged_at: string; action: string } | null;
}

const r = (v: number | null) =>
  v == null ? "—" : `${v >= 0 ? "+" : ""}${v.toFixed(2)}R`;

/** Edge-fading guard: each strategy's last 20 trades against its own record (Risk page). */
export function EdgeCheck() {
  const q = useQuery<{ mode: string; recent: number; strategies: Row[] }>(
    "/stats/edges",
    { pollMs: 300_000 },
  );
  const d = q.data;
  if (!d?.strategies.length) return null;
  return (
    <Card title="Edge check">
      <p className="muted small">
        Last {d.recent} trades against each strategy's own record. A strategy is
        flagged when it is losing lately and clearly worse than before. Guard:{" "}
        <b>{d.mode}</b> (Risk page, Bot and strategies).
      </p>
      <div className="scroll">
        <table data-testid="edge-check">
          <thead>
            <tr>
              <th>Strategy</th>
              <th className="num">Trades</th>
              <th className="num">Last {d.recent}</th>
              <th className="num">Before</th>
              <th>State</th>
            </tr>
          </thead>
          <tbody>
            {d.strategies.map((x) => (
              <tr key={x.strategy}>
                <td>{x.strategy}</td>
                <td className="num">{x.trades}</td>
                <td className={`num ${(x.recent_r ?? 0) < 0 ? "neg" : "pos"}`}>
                  {r(x.recent_r)}
                </td>
                <td className="num">{r(x.base_r)}</td>
                <td>
                  {x.skipped
                    ? "left alone"
                    : x.fading
                      ? `fading${x.flagged ? ` (${x.flagged.action.replace("_", " ")} ${x.flagged.flagged_at.slice(0, 10)})` : ""}`
                      : x.enough
                        ? "holding up"
                        : "too few trades"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}
