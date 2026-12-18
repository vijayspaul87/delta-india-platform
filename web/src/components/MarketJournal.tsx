// Journal -> Market: the AI analyst's check-ins every 15 minutes per symbol. The same questions
// are answered each time, with one call that is checked against the price afterwards (hit /
// missed / ran out of time); the scorecard shows what the calls are worth and feeds the next
// check-ins and the daily digest. Read-only: nothing here places or changes an order.
import { useState } from "react";
import { post, type Dec } from "../api";
import { fmt, time } from "../format";
import { useAction, useQuery } from "../hooks";
import { Badge, Card, Empty, ErrorText, toast } from "./ui";

export interface Rate {
  calls: number;
  hit: number;
  miss: number;
  time: number;
  hit_rate: number | null;
}

export interface Scorecard extends Rate {
  days: number;
  by_bias: Record<string, Rate>;
  by_confidence: Record<string, Rate>;
  by_trend: Record<string, Rate>;
}

export interface Checkin {
  id: number;
  symbol: string;
  at: string;
  price: Dec;
  trend: string | null;
  headline: string;
  answers: { key: string; q: string; a: string }[];
  bias: "up" | "down" | "range";
  confidence: "low" | "medium" | "high";
  target: Dec;
  invalid: Dec;
  horizon_min: number;
  watch: string | null;
  outcome: "hit" | "miss" | "time" | "bad_levels" | "no_data" | null;
  outcome_note: string | null;
  move_pct: Dec;
  by: string;
}

interface Feed {
  on: boolean;
  every_min: number;
  symbols: string[];
  scorecards: Record<string, Scorecard>;
  items: Checkin[];
}

const NAMES: Record<string, string> = { BTCUSD: "Bitcoin", XAUTUSD: "Gold" };

/** The badge for how a call turned out (an open call: when it is checked). */
export function outcomeBadge(
  c: Pick<Checkin, "outcome" | "at" | "horizon_min">,
): { text: string; kind: string } {
  switch (c.outcome) {
    case "hit":
      return { text: "HIT", kind: "ok" };
    case "miss":
      return { text: "MISSED", kind: "critical" };
    case "time":
      return { text: "RAN OUT OF TIME", kind: "info" };
    case "bad_levels":
      return { text: "BAD LEVELS", kind: "important" };
    case "no_data":
      return { text: "NO DATA", kind: "" };
    default: {
      const end = new Date(new Date(c.at).getTime() + c.horizon_min * 60_000);
      const hh = `${String(end.getHours()).padStart(2, "0")}:${String(end.getMinutes()).padStart(2, "0")}`;
      return { text: `CHECKING TILL ${hh}`, kind: "" };
    }
  }
}

/** "55% hit rate · 20 calls (11 hit, 9 missed, 3 ran out of time)". */
export function rateText(r: Rate): string {
  if (!r.calls) return "no graded calls yet";
  const pct = r.hit_rate === null ? "—" : `${Math.round(r.hit_rate * 100)}%`;
  return (
    `${pct} hit rate · ${r.calls} ${r.calls === 1 ? "call" : "calls"} (${r.hit} hit, ` +
    `${r.miss} missed, ${r.time} ran out of time)`
  );
}

/** The weakest group worth a warning: at least 3 calls and a hit rate under 40%. */
export function weakSpot(sc: Scorecard): string | null {
  let worst: [string, Rate] | null = null;
  for (const group of [sc.by_trend, sc.by_confidence, sc.by_bias]) {
    for (const [k, r] of Object.entries(group)) {
      if (r.calls >= 3 && r.hit_rate !== null && r.hit_rate < 0.4) {
        if (!worst || (r.hit_rate ?? 1) < (worst[1].hit_rate ?? 1)) worst = [k, r];
      }
    }
  }
  if (!worst) return null;
  const [k, r] = worst;
  return `Weak spot: ${k} calls hit ${Math.round((r.hit_rate ?? 0) * 100)}% of ${r.calls}`;
}

const BIAS_KIND = { up: "ok", down: "critical", range: "info" } as const;

export function MarketJournal() {
  const [sym, setSym] = useState("");
  const q = useQuery<Feed>(`/checkins?limit=40${sym ? `&symbol=${sym}` : ""}`);
  const a = useAction();
  const d = q.data;
  const askNow = (s: string) =>
    a.run(async () => {
      await post(`/checkins/${s}`);
      toast("ok", `${NAMES[s] ?? s}: check-in written`);
      q.reload();
    });
  return (
    <div className="market-journal" data-testid="market-journal">
      <Card title="Market journal">
        <p className="small">
          Every {d?.every_min ?? 15} minutes the analyst answers the same questions for each
          symbol (what the market is doing, the levels, what could go wrong, the open trades,
          what it learned) and makes one call. Each call is checked against the price when its
          window ends, and the record goes back into the next check-in and the daily digest.
        </p>
        {d && !d.on && (
          <p className="ta-off">The AI analyst is off: ANTHROPIC_API_KEY is not set on the server.</p>
        )}
        <div className="mj-scores">
          {(d?.symbols ?? []).map((s) => {
            const sc = d?.scorecards[s];
            const weak = sc ? weakSpot(sc) : null;
            return (
              <div key={s} className="mj-score" data-testid={`mj-score-${s}`}>
                <div className="mj-score-head">
                  <b>{NAMES[s] ?? s}</b> <span className="muted">{s}</span>
                  <button
                    type="button"
                    className="small"
                    disabled={a.busy || !d?.on}
                    onClick={() => void askNow(s)}
                  >
                    Ask now
                  </button>
                </div>
                <div className="small">{sc ? rateText(sc) : "—"}</div>
                {sc && sc.calls > 0 && (
                  <div className="muted small">
                    {Object.entries(sc.by_trend)
                      .filter(([, r]) => r.calls > 0)
                      .map(([k, r]) => `${k}: ${r.hit_rate === null ? "—" : Math.round(r.hit_rate * 100) + "%"} of ${r.calls}`)
                      .join(" · ")}
                  </div>
                )}
                {weak && <div className="mj-weak small">{weak}</div>}
              </div>
            );
          })}
        </div>
        <ErrorText error={a.error} />
      </Card>
      <Card title="Check-ins">
        <div className="idea-filter" role="group" aria-label="Market journal symbol">
          {["", ...(d?.symbols ?? [])].map((s) => (
            <button key={s || "all"} type="button" aria-pressed={sym === s} onClick={() => setSym(s)}>
              {s ? (NAMES[s] ?? s) : "All"}
            </button>
          ))}
        </div>
        {q.error && <ErrorText error={q.error} />}
        {d && d.items.length === 0 && (
          <Empty>No check-ins yet: the first one is written within {d.every_min} minutes.</Empty>
        )}
        <ul className="mj-list">
          {(d?.items ?? []).map((c) => {
            const ob = outcomeBadge(c);
            return (
              <li key={c.id} className="mj-item" data-testid="mj-item">
                <div className="ta-head">
                  <span className="muted small">{time(c.at)}</span>
                  <b>{NAMES[c.symbol] ?? c.symbol}</b>
                  <span className="small">@ {fmt(c.price)}</span>
                  <Badge kind={BIAS_KIND[c.bias]}>{c.bias.toUpperCase()}</Badge>
                  <span className="muted small">{c.confidence} confidence</span>
                  <Badge kind={ob.kind}>{ob.text}</Badge>
                </div>
                <p className="mj-headline">{c.headline}</p>
                <p className="small">
                  {c.bias === "range"
                    ? `Stays between ${fmt(c.invalid)} and ${fmt(c.target)}`
                    : `Target ${fmt(c.target)} · wrong ${c.bias === "up" ? "below" : "above"} ${fmt(c.invalid)}`}{" "}
                  · {c.horizon_min} min · 4h trend {c.trend ?? "?"}
                  {c.outcome_note && <span className="muted"> · {c.outcome_note}</span>}
                </p>
                {c.watch && (
                  <p className="small">
                    <b>Watch:</b> {c.watch}
                  </p>
                )}
                <details>
                  <summary className="small">The {c.answers.length} questions and answers</summary>
                  <dl className="mj-qa">
                    {c.answers.map((x) => (
                      <div key={x.key}>
                        <dt>{x.q}</dt>
                        <dd>{x.a || "—"}</dd>
                      </div>
                    ))}
                  </dl>
                </details>
              </li>
            );
          })}
        </ul>
      </Card>
    </div>
  );
}
