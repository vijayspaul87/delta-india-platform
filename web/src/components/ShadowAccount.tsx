import { pnlClass, signed } from "../format";
import { useQuery } from "../hooks";
import { Badge, ErrorText } from "./ui";

/** GET /stats/shadow (engine/common/trading/shadow.py). */
export interface Shadow {
  trades: number;
  net: number;
  min_trades: number;
  left_out: number;
  rules: {
    rule: string;
    name: string;
    net: number;
    difference: number;
    skipped: number;
    verdict: "few" | "same" | "better" | "worse";
  }[];
}

const WORD = { few: "too few trades", same: "could be luck", better: "clearly better", worse: "clearly worse" };
const KIND = { few: undefined, same: undefined, better: "ok", worse: "critical" };
const usd = (v: number) => <span className={pnlClass(v)}>{signed(v)} $</span>;

/** Your own trades again, with the same entries, under fixed rules. */
export function ShadowAccount({ days }: { days: number }) {
  const q = useQuery<Shadow>(`/stats/shadow?days=${days}`);
  const s = q.data;
  return (
    <div data-testid="shadow-account">
      <h4>Shadow account: what your habits cost or earned</h4>
      <ErrorText error={q.error} />
      {!s && !q.error && <p className="small muted">Replaying your trades...</p>}
      {s && s.trades === 0 && <p className="small muted">No trade with stored prices to replay.</p>}
      {s && s.trades > 0 && (
        <>
          <p className="small">
            You: <b>{usd(s.net)}</b> on {s.trades} trades, after estimated fees. The same entries under fixed rules:
          </p>
          <ul className="small">
            {s.rules.map((r) => (
              <li key={r.rule}>
                {r.name}: {usd(r.net)} ({Math.abs(r.difference).toFixed(2)} $ {r.difference >= 0 ? "more" : "less"}
                {r.skipped ? `, ${r.skipped} trades skipped` : ""}) <Badge kind={KIND[r.verdict]}>{WORD[r.verdict]}</Badge>
              </li>
            ))}
          </ul>
          <p className="small muted">
            A replay on past prices, not a promise. "Clearly" needs {s.min_trades} trades or more.
            {s.left_out ? ` ${s.left_out} trades left out: no prices stored.` : ""}
          </p>
        </>
      )}
    </div>
  );
}
