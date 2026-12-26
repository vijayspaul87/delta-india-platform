import { useState } from "react";
import { put } from "../api";
import { useAction, useQuery } from "../hooks";
import { ShadowAccount } from "./ShadowAccount";
import { Empty, ErrorText, toast } from "./ui";
import { fmt, pnlClass, signed } from "../format";

interface Bucket {
  key: string | number;
  trades: number;
  wins: number;
  win_rate: number | null;
  net: number;
  per_trade: number | null;
  avg_r: number | null;
}

interface Trade {
  symbol: string;
  side: "long" | "short";
  opened_ist: string;
  entry_price: number;
  exit_price: number;
  planned_entry?: number;
  stop_loss?: number;
  exit_stop?: number;
  slip_entry_bps?: number | null;
  slip_exit_bps?: number | null;
  pnl: number;
  fees: number;
  r?: number;
  trend: string | null;
}

export interface Card {
  days: number;
  summary: Bucket & {
    gross: number;
    fees: number;
    profit_factor: number | null;
    avg_win: number | null;
    avg_loss: number | null;
    avg_slip_entry_bps: number | null;
    avg_slip_exit_bps: number | null;
  };
  by_hour: Bucket[];
  by_weekday: Bucket[];
  by_symbol: Bucket[];
  by_side: Bucket[];
  by_trend: Bucket[];
  by_hold: Bucket[];
  bad_hours: number[];
  insights: string[];
  guard: { bad_hours: string; mode: "off" | "warn" | "block" };
  trades: Trade[];
}

const n = (v: unknown) => Number(v ?? 0);

/** Hours (IST) from the report card that lost money, as the Risk page's bad_hours text. */
export function hoursText(hours: number[]): string {
  return [...hours].sort((a, b) => a - b).join(",");
}

function Table({
  title,
  rows,
  label,
}: {
  title: string;
  rows: Bucket[];
  label?: (k: Bucket["key"]) => string;
}) {
  if (!rows.length) return null;
  return (
    <div className="rc-table">
      <h4>{title}</h4>
      <table>
        <thead>
          <tr>
            <th></th>
            <th className="num">Trades</th>
            <th className="num">Win %</th>
            <th className="num">Net $</th>
            <th className="num">Avg R</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((b) => (
            <tr key={String(b.key)}>
              <td>{label ? label(b.key) : String(b.key)}</td>
              <td className="num">{b.trades}</td>
              <td className="num">{b.win_rate ?? "—"}</td>
              <td className={`num ${pnlClass(b.net)}`}>{signed(b.net)}</td>
              <td className="num">{b.avg_r ?? "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** 24 bars, one per IST hour: green made money, red lost; the hours you guard are outlined. */
function HourBars({ rows, guarded }: { rows: Bucket[]; guarded: Set<number> }) {
  const by = new Map(rows.map((b) => [Number(b.key), b]));
  const max = Math.max(1, ...rows.map((b) => Math.abs(n(b.net))));
  return (
    <div className="rc-hours" data-testid="rc-hours">
      {Array.from({ length: 24 }, (_, h) => {
        const b = by.get(h);
        const v = n(b?.net);
        return (
          <div
            key={h}
            className={`rc-hour ${guarded.has(h) ? "guarded" : ""}`}
            title={
              b
                ? `${String(h).padStart(2, "0")}:00 IST · ${b.trades} trades · ${signed(v)} $`
                : `${h}:00 IST · no trades`
            }
          >
            <div className="rc-bar-wrap">
              <div
                className={`rc-bar ${v >= 0 ? "pos" : "neg"}`}
                style={{ height: `${(Math.abs(v) / max) * 100}%` }}
              />
            </div>
            <span className="small muted">{h}</span>
          </div>
        );
      })}
    </div>
  );
}

export function ReportCard() {
  const [days, setDays] = useState(90);
  const q = useQuery<Card>(`/stats/mine?days=${days}`);
  const a = useAction();
  const c = q.data;
  const guarded = new Set(
    (c?.guard.bad_hours ?? "")
      .split(",")
      .filter((x) => x !== "")
      .map(Number),
  );
  const guard = (hours: number[], mode: "warn" | "block") =>
    a.run(async () => {
      await put("/risk-limits", {
        bad_hours: hoursText(hours),
        bad_hours_mode: mode,
      });
      toast("ok", `Your losing hours (${hoursText(hours)} IST): ${mode}`);
      q.reload();
    });
  return (
    <div className="report-card" data-testid="report-card">
      <div className="row">
        <label className="inline">
          Period{" "}
          <select
            aria-label="Report period"
            value={days}
            onChange={(e) => setDays(Number(e.target.value))}
          >
            <option value={30}>30 days</option>
            <option value={90}>90 days</option>
            <option value={180}>180 days</option>
            <option value={365}>1 year</option>
          </select>
        </label>
        <span className="muted small">
          Your own trades only (bots and strategies are on the Bot page). Times
          are India time.
        </span>
      </div>
      <ErrorText error={q.error ?? a.error} />
      {c && !c.summary.trades && (
        <Empty>No closed trades of yours in this period yet.</Empty>
      )}
      {c && c.summary.trades > 0 && (
        <>
          <dl className="rc-summary">
            <dt>Trades</dt>
            <dd>{c.summary.trades}</dd>
            <dt>Win rate</dt>
            <dd>{c.summary.win_rate}%</dd>
            <dt>Net (after fees)</dt>
            <dd className={pnlClass(c.summary.net)}>
              {signed(c.summary.net)} $
            </dd>
            <dt>Profit factor</dt>
            <dd>{c.summary.profit_factor ?? "—"}</dd>
            <dt>Avg win / loss</dt>
            <dd>
              {fmt(c.summary.avg_win)} / {fmt(c.summary.avg_loss)}
            </dd>
            <dt>Avg R</dt>
            <dd>{c.summary.avg_r ?? "—"}</dd>
            <dt>Fees</dt>
            <dd>{fmt(c.summary.fees)} $</dd>
            <dt>Slippage in / stop out</dt>
            <dd>
              {c.summary.avg_slip_entry_bps ?? "—"} /{" "}
              {c.summary.avg_slip_exit_bps ?? "—"} bps
            </dd>
          </dl>
          <ul className="rc-insights" data-testid="rc-insights">
            {c.insights.map((x) => (
              <li key={x}>{x}</li>
            ))}
          </ul>
          <ShadowAccount days={days} />
          <h4>By hour (IST)</h4>
          <HourBars rows={c.by_hour} guarded={guarded} />
          <div className="row rc-guard">
            {c.bad_hours.length > 0 ? (
              <>
                <span>
                  Losing hours:{" "}
                  <b>{c.bad_hours.map((h) => `${h}:00`).join(", ")}</b>
                </span>
                <button
                  type="button"
                  disabled={a.busy}
                  onClick={() => void guard(c.bad_hours, "warn")}
                >
                  Warn me in these hours
                </button>
                <button
                  type="button"
                  className="danger"
                  disabled={a.busy}
                  onClick={() => void guard(c.bad_hours, "block")}
                >
                  Block my orders in these hours
                </button>
              </>
            ) : (
              <span className="muted small">
                No hour with 3+ trades lost money overall.
              </span>
            )}
            <span className="muted small">
              Now:{" "}
              {c.guard.mode === "off"
                ? "no guard"
                : `${c.guard.mode} in ${c.guard.bad_hours || "no hours"}`}{" "}
              (Risk page)
            </span>
          </div>
          <div className="rc-grid">
            <Table title="With / against the 4h trend" rows={c.by_trend} />
            <Table title="Long / short" rows={c.by_side} />
            <Table title="Weekday" rows={c.by_weekday} />
            <Table title="Symbol" rows={c.by_symbol} />
            <Table title="How long you held" rows={c.by_hold} />
          </div>
          <h4>Fills against your plan</h4>
          <div className="scroll">
            <table data-testid="rc-trades">
              <thead>
                <tr>
                  <th>Opened (IST)</th>
                  <th>Symbol</th>
                  <th>Side</th>
                  <th className="num">Planned</th>
                  <th className="num">Filled</th>
                  <th className="num">Slip in</th>
                  <th className="num">Stop</th>
                  <th className="num">Exit</th>
                  <th className="num">Slip out</th>
                  <th className="num">Fees</th>
                  <th className="num">PnL</th>
                  <th className="num">R</th>
                  <th>Trend</th>
                </tr>
              </thead>
              <tbody>
                {c.trades.map((t, i) => (
                  <tr key={`${t.opened_ist}-${i}`}>
                    <td>{t.opened_ist}</td>
                    <td>{t.symbol}</td>
                    <td>{t.side}</td>
                    <td className="num">{fmt(t.planned_entry)}</td>
                    <td className="num">{fmt(t.entry_price)}</td>
                    <td
                      className={`num ${n(t.slip_entry_bps) > 0 ? "neg" : ""}`}
                    >
                      {t.slip_entry_bps ?? "—"}
                    </td>
                    <td className="num">{fmt(t.exit_stop ?? t.stop_loss)}</td>
                    <td className="num">{fmt(t.exit_price)}</td>
                    <td
                      className={`num ${n(t.slip_exit_bps) > 0 ? "neg" : ""}`}
                    >
                      {t.slip_exit_bps ?? "—"}
                    </td>
                    <td className="num">{fmt(t.fees)}</td>
                    <td className={`num ${pnlClass(t.pnl)}`}>
                      {signed(t.pnl)}
                    </td>
                    <td className="num">{t.r ?? "—"}</td>
                    <td>{t.trend ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="muted small">
            Slippage in basis points (1 bp = 0.01%): positive = filled worse
            than planned (your limit price, or the price when you sent a market
            order); "slip out" is a stop-loss exit against its stop price. Fees
            are estimated from Delta's maker / taker rates; funding is not
            counted yet.
          </p>
        </>
      )}
    </div>
  );
}
