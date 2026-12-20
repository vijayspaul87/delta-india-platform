import { EdgeCheck } from "./EdgeCheck";
import { useState } from "react";
import { useQuery } from "../hooks";
import { Badge, Card, Empty, ErrorText, Tabs } from "./ui";

export interface SplitRow {
  key: string;
  trades: number;
  win_rate: number | null;
  avg_r: number | null;
  net_usd: number;
}

export interface StrategyResult {
  strategy: string;
  trades: number;
  win_rate: number | null;
  net_usd: number;
  fees_usd: number;
  avg_r: number | null;
  total_r: number;
  profit_factor: number | null;
  expectancy_usd: number | null;
  worst_losing_run: number;
  max_dd_r: number;
  last10_avg_r: number | null;
  avg_hold_min: number | null;
  refused: number;
  cancelled: number;
  curve: [string, number][];
  backtest: {
    trades: number;
    win_rate: number;
    avg_r: number;
    profit_factor: number | null;
    symbol?: string;
    days?: number;
  } | null;
  verdict: "ok" | "warn" | "bad" | "wait";
  verdict_text: string;
}

export interface BotAnalysisData {
  mode: "paper" | "live";
  days: number | null;
  total: {
    trades: number;
    avg_r: number | null;
    net_usd: number;
    win_rate: number | null;
  };
  strategies: StrategyResult[];
  splits: Record<string, SplitRow[]>;
}

const MODES = [
  ["paper", "Paper"],
  ["live", "Live"],
] as const;
const PERIODS = [
  ["7", "7 days"],
  ["30", "30 days"],
  ["90", "90 days"],
  ["0", "All time"],
] as const;
const SPLITS: [string, string][] = [
  ["side", "Long / short"],
  ["hour_ist", "Time of day (IST)"],
  ["symbol", "Symbol"],
  ["entry", "Entry kind"],
  ["exit", "Exit"],
];
const VERDICT: Record<StrategyResult["verdict"], [string, string]> = {
  ok: ["ok", "ON TRACK"],
  warn: ["important", "WATCH"],
  bad: ["critical", "LOSING"],
  wait: ["", "TOO EARLY"],
};

export const r = (v: number | null | undefined) =>
  v == null ? "—" : `${v >= 0 ? "+" : "−"}${Math.abs(v).toFixed(2)}R`;
const usd = (v: number | null | undefined) =>
  v == null ? "—" : `${v >= 0 ? "+" : "−"}$${Math.abs(v).toFixed(2)}`;
const cls = (v: number | null | undefined) =>
  v == null || v === 0 ? "" : v > 0 ? "pos" : "neg";

/** SVG points for a cumulative-R curve (0 line included in the scale). */
export function curvePoints(
  curve: [string, number][],
  w = 160,
  h = 40,
): { points: string; zeroY: number } {
  const ys = [0, ...curve.map((c) => c[1])];
  const lo = Math.min(...ys);
  const hi = Math.max(...ys);
  const span = hi - lo || 1;
  const y = (v: number) => +(h - ((v - lo) / span) * h).toFixed(1);
  const step = w / Math.max(1, ys.length - 1);
  return {
    points: ys.map((v, i) => `${+(i * step).toFixed(1)},${y(v)}`).join(" "),
    zeroY: y(0),
  };
}

function Curve({ curve }: { curve: [string, number][] }) {
  if (!curve.length) return <span className="muted">—</span>;
  const { points, zeroY } = curvePoints(curve);
  const last = curve[curve.length - 1]?.[1] ?? 0;
  return (
    <svg
      width="160"
      height="40"
      viewBox="0 0 160 40"
      role="img"
      aria-label={`Cumulative ${r(last)}`}
    >
      <line
        x1="0"
        x2="160"
        y1={zeroY}
        y2={zeroY}
        stroke="currentColor"
        opacity="0.25"
      />
      <polyline
        points={points}
        fill="none"
        stroke={last >= 0 ? "var(--green, #16a34a)" : "var(--red, #dc2626)"}
        strokeWidth="2"
      />
    </svg>
  );
}

/** Bot -> Analysis: how each strategy is doing on paper (or live), and against its backtest. */
export function BotAnalysis() {
  const [mode, setMode] = useState<"paper" | "live">("paper");
  const [days, setDays] = useState<(typeof PERIODS)[number][0]>("30");
  const [pick, setPick] = useState<string>("");
  const q = useQuery<BotAnalysisData>(
    `/bot/analysis?mode=${mode}&days=${days}${pick ? `&strategy=${encodeURIComponent(pick)}` : ""}`,
    { pollMs: 60_000 },
  );
  const a = q.data;
  return (
    <>
      <Card
        title="Results by strategy"
        actions={
          <>
            <Tabs tabs={MODES} value={mode} onChange={setMode} />
            <Tabs tabs={PERIODS} value={days} onChange={setDays} />
          </>
        }
      >
        <ErrorText error={q.error} />
        {a && (
          <p className="small">
            {a.total.trades} closed trades · win {a.total.win_rate ?? "—"}% ·{" "}
            <b className={cls(a.total.avg_r)}>{r(a.total.avg_r)} per trade</b> ·{" "}
            <span className={cls(a.total.net_usd)}>{usd(a.total.net_usd)}</span>
            <span className="muted">
              {" "}
              · R = P&amp;L ÷ planned risk, fees included
            </span>
          </p>
        )}
        {a?.strategies.length ? (
          <div className="scroll">
            <table data-testid="bot-analysis">
              <thead>
                <tr>
                  <th>Strategy</th>
                  <th>Verdict</th>
                  <th>Trades</th>
                  <th>Win</th>
                  <th>R / trade</th>
                  <th>Total</th>
                  <th>PF</th>
                  <th>Max DD</th>
                  <th>Last 10</th>
                  <th>Backtest</th>
                  <th>Curve (R)</th>
                </tr>
              </thead>
              <tbody>
                {a.strategies.map((s) => (
                  <tr
                    key={s.strategy}
                    className={pick === s.strategy ? "selected" : undefined}
                  >
                    <td>
                      <button
                        className="link"
                        onClick={() =>
                          setPick(pick === s.strategy ? "" : s.strategy)
                        }
                        title="Show the splits for this strategy"
                      >
                        {s.strategy}
                      </button>
                    </td>
                    <td title={s.verdict_text}>
                      <Badge kind={VERDICT[s.verdict][0]}>
                        {VERDICT[s.verdict][1]}
                      </Badge>
                      <div className="muted small">{s.verdict_text}</div>
                    </td>
                    <td>
                      {s.trades}
                      {(s.refused > 0 || s.cancelled > 0) && (
                        <div className="muted small">
                          {s.refused ? `${s.refused} refused` : ""}
                          {s.refused && s.cancelled ? " · " : ""}
                          {s.cancelled ? `${s.cancelled} unfilled` : ""}
                        </div>
                      )}
                    </td>
                    <td>{s.win_rate == null ? "—" : `${s.win_rate}%`}</td>
                    <td className={cls(s.avg_r)}>
                      <b>{r(s.avg_r)}</b>
                      <div className="muted small">{usd(s.expectancy_usd)}</div>
                    </td>
                    <td className={cls(s.total_r)}>
                      {r(s.total_r)}
                      <div className="small">{usd(s.net_usd)}</div>
                    </td>
                    <td>{s.profit_factor ?? "—"}</td>
                    <td>
                      {s.max_dd_r ? `−${s.max_dd_r.toFixed(2)}R` : "—"}
                      <div className="muted small">
                        {s.worst_losing_run} losses in a row
                      </div>
                    </td>
                    <td className={cls(s.last10_avg_r)}>{r(s.last10_avg_r)}</td>
                    <td>
                      {s.backtest ? (
                        <>
                          {r(s.backtest.avg_r)}
                          <div className="muted small">
                            {s.backtest.trades} trades
                            {s.backtest.symbol ? ` · ${s.backtest.symbol}` : ""}
                            {s.backtest.days ? ` · ${s.backtest.days}d` : ""}
                          </div>
                        </>
                      ) : (
                        <span className="muted small">
                          none: run one on Strategies
                        </span>
                      )}
                    </td>
                    <td>
                      <Curve curve={s.curve} />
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
              : `No closed ${mode} bot trades in this period.`}
          </Empty>
        )}
        <p className="muted small">
          Under 20 trades is too early to judge. A strategy is a live_small
          candidate when it is profitable over enough trades and close to its
          backtest. Ask the AI analyst in Mattermost: <code>/ask paper</code>.
        </p>
      </Card>
      {a && a.total.trades > 0 && (
        <Card
          title={`Where it wins and loses${pick ? `: ${pick}` : ": all strategies"}`}
          actions={
            pick ? (
              <button className="small" onClick={() => setPick("")}>
                All strategies
              </button>
            ) : undefined
          }
        >
          <div className="split-grid">
            {SPLITS.map(([key, label]) => (
              <div key={key}>
                <h4>{label}</h4>
                <table data-testid={`split-${key}`}>
                  <tbody>
                    {(a.splits[key] ?? []).map((g) => (
                      <tr key={g.key}>
                        <td>{g.key}</td>
                        <td className="muted">{g.trades} tr</td>
                        <td>{g.win_rate == null ? "—" : `${g.win_rate}%`}</td>
                        <td className={cls(g.avg_r)}>
                          <b>{r(g.avg_r)}</b>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ))}
          </div>
        </Card>
      )}
      <EdgeCheck />
    </>
  );
}
