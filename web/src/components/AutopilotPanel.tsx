import { useState } from "react";
import { put, type Dec } from "../api";
import { ago, fmt, price, time } from "../format";
import { useAction, useQuery } from "../hooks";
import { Badge, Card, Empty, ErrorText, toast } from "./ui";

/** GET /autopilot (api/routes/autopilot.py). */
export interface ApExits {
  tp_r: number;
  be_r: number;
  trail_after_r: number;
  trail_atr: number;
  max_hold_min: number;
}
export interface ApTrade {
  id: number;
  unit: string;
  sl_units: number;
  tp_units: number;
  symbol: string;
  mode?: "paper" | "live";
  filled?: boolean;
  side: "buy" | "sell";
  size: number;
  entry: Dec;
  stop: Dec;
  target: Dec;
  opened_at: string;
  closed_at: string | null;
  exit_price: Dec;
  exit_reason: string | null;
  exit_text: string | null;
  lesson?: string | null;
  pnl_usd: Dec;
  r: Dec;
  mfe_r: Dec;
  mae_r: Dec;
  setup: string | null;
  setup_name: string | null;
  why: string | null;
  context: Record<string, unknown>;
  plan: { stop_method?: string; risk_pct?: number; risk_atr?: number | null };
  events: { e: string; stop: number; r: number }[];
}
interface Check {
  name: string;
  text: string;
  ok: boolean;
}
export interface ApBook {
  symbol: string;
  label: string;
  mode: "off" | "paper" | "live";
  risk_usd: Dec;
  max_trades_day: number;
  daily_loss_r: Dec;
  paused_until: string | null;
  pause_reason: string | null;
  stop_band_pct: [number, number] | null;
  unit: string;
  price: number | null;
  stop_band_units: [number, number] | null;
  exits: ApExits;
  exits_learned: boolean;
  record: {
    trades: number;
    avg_r: number | null;
    win_rate: number | null;
    pf: number | null;
    total_r: number;
  };
  live_record?: ApBook["record"];
  ready: { ready: boolean; checks: Check[] };
  today: { trades: number; r: Dec; pnl_usd: Dec };
  open: ApTrade | null;
  last: { ts: number; text: string } | null;
  log: { ts: number; text: string }[];
  levels?: {
    below: ApLevel[];
    above: ApLevel[];
    count: number;
    strong: number;
    age_h: number | null;
  };
}
export interface ApLevel {
  price: number;
  touches: number;
  held: number;
  broke: number;
  hold_rate: number | null;
  away_units: number;
}
interface ApPlay {
  symbol: string;
  setup: string;
  setup_name: string;
  state: "learning" | "on" | "off";
  trades: number;
  avg_r: Dec;
  win_rate: Dec;
  reason: string | null;
  hist_trades?: number | null;
  hist_avg_r?: Dec;
  hist_win_rate?: Dec;
  hist_days?: number | null;
}

/** A key level in plain words: "49,850 (4 swings, held 3 of 4) · 1,200 pts away". */
export function levelText(l: ApLevel, unit: string): string {
  const tests = l.held + l.broke;
  const held = tests ? `held ${l.held} of ${tests}` : "not retested yet";
  return `${price(l.price)} (${l.touches} swings, ${held}) · ${units(l.away_units, unit)} away`;
}

/** The history replay of a setup: "42 trades · +0.31R / trade · 48% won (90 days)". */
export function histText(p: Pick<ApPlay, "hist_trades" | "hist_avg_r" | "hist_win_rate" | "hist_days">): string {
  if (p.hist_trades === null || p.hist_trades === undefined) return "not replayed yet";
  if (!p.hist_trades) return `no setups in ${p.hist_days ?? 90} days`;
  const won = p.hist_win_rate === null || p.hist_win_rate === undefined ? "" : ` · ${Math.round(Number(p.hist_win_rate))}% won`;
  return `${p.hist_trades} trades · ${fmtR(p.hist_avg_r)} / trade${won} (${p.hist_days ?? 90} days)`;
}
interface ApResp {
  books: ApBook[];
  playbook: ApPlay[];
  journal: ApTrade[];
}

/** A distance in the symbol's own units: "1,000 pts" (BTC), "10,000 pips" (gold). */
export function units(v: number | null | undefined, unit: string): string {
  if (v === null || v === undefined) return "—";
  const n = Math.round(v).toLocaleString("en-US");
  return `${n} ${unit === "points" ? "pts" : unit}`;
}

/** "+$5.00" / "−$5.20". */
export function usd(v: Dec | undefined): string {
  const n = Number(v ?? 0);
  return `${n >= 0 ? "+" : "−"}$${Math.abs(n).toFixed(2)}`;
}

/** "+1.25R" / "−0.50R" / "—". */
export function fmtR(v: Dec | undefined): string {
  if (v === null || v === undefined || v === "") return "—";
  const n = Number(v);
  return `${n >= 0 ? "+" : "−"}${Math.abs(n).toFixed(2)}R`;
}

/** The exit rules in plain words. */
export function exitsText(e: ApExits): string {
  const parts = [`target ${e.tp_r}R`];
  parts.push(e.be_r ? `stop to entry at +${e.be_r}R` : "no break-even");
  parts.push(
    e.trail_after_r
      ? `trail ${e.trail_atr} ATR from +${e.trail_after_r}R`
      : "no trailing",
  );
  parts.push(`time stop ${Math.round(e.max_hold_min / 60)} h`);
  return parts.join(" · ");
}

/** OFF / PAUSED / PAPER / LIVE for a book. */
export function bookState(
  b: Pick<ApBook, "mode" | "paused_until">,
  now = Date.now(),
): "OFF" | "PAUSED" | "PAPER" | "LIVE" {
  if (b.mode === "off") return "OFF";
  if (b.paused_until && new Date(b.paused_until).getTime() > now)
    return "PAUSED";
  return b.mode === "live" ? "LIVE" : "PAPER";
}

/** The LIVE button: why it is disabled (null: it can be pressed). */
export function liveBlock(b: Pick<ApBook, "mode" | "ready">): string | null {
  if (b.mode === "live") return null;
  if (!b.ready.ready) return "Live opens when every readiness check passes";
  return null;
}

/** The confirmation shown before a book goes live. */
export function liveConfirmText(b: Pick<ApBook, "label" | "risk_usd" | "max_trades_day">): string {
  return (
    `Turn the ${b.label} autopilot LIVE? It will place REAL orders by itself ` +
    `(risk $${fmt(b.risk_usd)} a trade, max ${b.max_trades_day} a day), ` +
    "through Risk like every order. You can turn it off any time."
  );
}

const STATE_KIND: Record<string, string> = {
  on: "ok",
  off: "critical",
  learning: "info",
};

function Book({
  b,
  onChange,
  busy,
}: {
  b: ApBook;
  onChange: (body: object, msg: string) => void;
  busy: boolean;
}) {
  const st = bookState(b);
  const rec = b.record;
  const o = b.open;
  return (
    <section className="ap-book" data-testid={`ap-book-${b.symbol}`}>
      <header className="ap-book-head">
        <div>
          <b>{b.label}</b> <span className="muted small">{b.symbol}</span>{" "}
          <Badge
            kind={
              st === "LIVE"
                ? "critical"
                : st === "PAPER"
                  ? "info"
                  : st === "PAUSED"
                    ? "important"
                    : ""
            }
          >
            {st}
          </Badge>
          {b.ready.ready && b.mode !== "live" && (
            <Badge kind="ok">READY FOR LIVE · your call</Badge>
          )}
        </div>
        <div className="idea-mode">
          <button
            type="button"
            className={b.mode === "off" ? "primary" : ""}
            aria-pressed={b.mode === "off"}
            aria-label={`${b.symbol} autopilot off`}
            disabled={busy}
            onClick={() =>
              onChange({ mode: "off" }, `${b.symbol} autopilot OFF`)
            }
          >
            OFF
          </button>
          <button
            type="button"
            className={b.mode === "paper" ? "primary" : ""}
            aria-pressed={b.mode === "paper"}
            aria-label={`${b.symbol} autopilot paper`}
            disabled={busy}
            onClick={() =>
              onChange({ mode: "paper" }, `${b.symbol} autopilot PAPER`)
            }
          >
            PAPER
          </button>
          <button
            type="button"
            className={b.mode === "live" ? "danger" : ""}
            aria-pressed={b.mode === "live"}
            aria-label={`${b.symbol} autopilot live`}
            title={liveBlock(b) ?? "Real orders through Risk -> Execution (needs your code)"}
            disabled={busy || liveBlock(b) !== null}
            onClick={() => {
              if (b.mode === "live") return;
              if (window.confirm(liveConfirmText(b)))
                onChange({ mode: "live" }, `${b.symbol} autopilot LIVE`);
            }}
          >
            LIVE
          </button>
        </div>
      </header>
      {st === "PAUSED" && (
        <p className="small ap-paused">
          Paused until {time(b.paused_until)}: {b.pause_reason}{" "}
          <button
            type="button"
            className="link"
            disabled={busy}
            onClick={() => onChange({ resume: true }, `${b.symbol} resumed`)}
          >
            Resume now
          </button>
        </p>
      )}
      <dl className="ap-stats">
        <div>
          <dt>Today</dt>
          <dd>
            {b.today.trades} {b.today.trades === 1 ? "trade" : "trades"} ·{" "}
            <span className={Number(b.today.r) >= 0 ? "pos" : "neg"}>
              {fmtR(b.today.r)}
            </span>
          </dd>
        </div>
        <div>
          <dt>Record</dt>
          <dd>
            {rec.trades} closed · {fmtR(rec.avg_r)} / trade · win{" "}
            {rec.win_rate ?? "—"}% · total{" "}
            <span className={rec.total_r >= 0 ? "pos" : "neg"}>
              {fmtR(rec.total_r)}
            </span>
          </dd>
        </div>
        {(b.mode === "live" || (b.live_record?.trades ?? 0) > 0) && b.live_record && (
          <div>
            <dt>Live record</dt>
            <dd>
              {b.live_record.trades} closed · {fmtR(b.live_record.avg_r)} / trade · total{" "}
              <span className={b.live_record.total_r >= 0 ? "pos" : "neg"}>
                {fmtR(b.live_record.total_r)}
              </span>
            </dd>
          </div>
        )}
        <div>
          <dt>Risk</dt>
          <dd>
            ${fmt(b.risk_usd)} a trade · max {b.max_trades_day} / day · stops
            after −{fmt(b.daily_loss_r, 0)}R a day
          </dd>
        </div>
        <div>
          <dt>Stop-loss</dt>
          <dd>
            beyond the setup&apos;s structure, at least 0.8 ATR,{" "}
            {b.stop_band_units
              ? `${units(b.stop_band_units[0], b.unit)} – ${units(b.stop_band_units[1], b.unit)}`
              : ""}{" "}
            <span className="muted">
              ({b.stop_band_pct?.[0]}–{b.stop_band_pct?.[1]}% of price)
            </span>
          </dd>
        </div>
        <div>
          <dt>Exits</dt>
          <dd>
            {exitsText(b.exits)}{" "}
            <span className="muted">
              ({b.exits_learned ? "learned from its trades" : "starting rules"})
            </span>
          </dd>
        </div>
        <div data-testid={`ap-levels-${b.symbol}`}>
          <dt>Key levels</dt>
          <dd>
            {b.levels && b.levels.strong > 0 ? (
              <>
                {b.levels.above.length > 0 && (
                  <div className="small">
                    <span className="neg">Resistance</span>{" "}
                    {b.levels.above.map((l) => levelText(l, b.unit)).join(" · ")}
                  </div>
                )}
                {b.levels.below.length > 0 && (
                  <div className="small">
                    <span className="pos">Support</span>{" "}
                    {b.levels.below.map((l) => levelText(l, b.unit)).join(" · ")}
                  </div>
                )}
                <div className="muted small">
                  {b.levels.strong} strong of {b.levels.count} levels learned from 60 days of
                  prices; pullbacks are bought / sold at these
                </div>
              </>
            ) : (
              <span className="muted small">
                Learning from past prices (rebuilt every night): none strong yet
              </span>
            )}
          </dd>
        </div>
      </dl>
      {o ? (
        <div className="ap-open" data-testid={`ap-open-${b.symbol}`}>
          {o.mode === "live" && (
            <Badge kind="critical">{o.filled ? "LIVE" : "LIVE · waiting for the fill"}</Badge>
          )}{" "}
          <b className={o.side === "buy" ? "pos" : "neg"}>
            {o.side === "buy" ? "LONG" : "SHORT"} {o.size}
          </b>{" "}
          @ {price(o.entry)} · SL {price(o.stop)} ({units(o.sl_units, o.unit)})
          · TP {price(o.target)} ({units(o.tp_units, o.unit)}) · {o.setup_name}
          {o.events.length > 0 && (
            <span className="muted">
              {" "}
              ·{" "}
              {o.events[o.events.length - 1]!.e === "be"
                ? "stop at break-even"
                : o.events[o.events.length - 1]!.e === "trend"
                  ? "trend turned: profit locked"
                  : "trailing"}
            </span>
          )}
          <div className="muted small">{o.why}</div>
        </div>
      ) : (
        <p className="muted small">
          No open trade.{" "}
          {b.last ? `Last check ${ago(b.last.ts * 1000)}: ${b.last.text}` : ""}
        </p>
      )}
      <details>
        <summary className="small">
          Ready for live? {b.ready.checks.filter((c) => c.ok).length}/
          {b.ready.checks.length} checks
        </summary>
        <ul className="ap-checks">
          {b.ready.checks.map((c) => (
            <li key={c.name} className={c.ok ? "pos" : "muted"}>
              {c.ok ? "✓" : "✗"} {c.text}
            </li>
          ))}
        </ul>
        <p className="muted small">
          When all pass the LIVE button opens. Going live stays your decision
          (with your code); four losses in a row put it back to paper.
        </p>
      </details>
      {b.log.length > 0 && (
        <details>
          <summary className="small">Decisions ({b.log.length})</summary>
          <ul className="ap-log small">
            {b.log.slice(0, 10).map((l, i) => (
              <li key={i}>
                <span className="muted">{ago(l.ts * 1000)}</span> {l.text}
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}

export function AutopilotPanel() {
  const q = useQuery<ApResp>("/autopilot?limit=100", { pollMs: 30_000 });
  const a = useAction();
  const [sym, setSym] = useState("all");
  const change = (symbol: string) => (body: object, msg: string) =>
    void a.run(async () => {
      await put(`/autopilot/${symbol}`, body);
      toast("ok", msg);
      q.reload();
    });
  const journal = (q.data?.journal ?? []).filter(
    (t) => sym === "all" || t.symbol === sym,
  );
  return (
    <>
      <Card title="Autopilot">
        <p className="small">
          The autopilot trades <b>bitcoin and gold separately</b>, by itself: in
          paper (no orders) until a book passes its readiness checks and you
          turn it LIVE (real orders, always through Risk; you can turn it off
          any time). It takes the idea types that pay on each symbol,
          puts the stop-loss beyond the setup&apos;s structure (never inside the
          noise), <b>cuts losers</b> (break-even at +1R, a time stop, a 4h trend
          turning against it, a daily loss cap and a pause after a losing
          streak) and <b>lets winners run</b> (trailing stop). Every night it
          reviews its journal: drops setup types that lose and re-tests its
          exits on its own trades.
        </p>
        <ErrorText error={q.error ?? a.error} />
        <div className="ap-books">
          {(q.data?.books ?? []).map((b) => (
            <Book
              key={b.symbol}
              b={b}
              busy={a.busy}
              onChange={change(b.symbol)}
            />
          ))}
        </div>
      </Card>
      <Card title="Playbook (learned nightly)">
        {q.data?.playbook.length ? (
          <div className="table-wrap">
            <table data-testid="ap-playbook">
              <thead>
                <tr>
                  <th>Symbol</th>
                  <th>Setup</th>
                  <th>State</th>
                  <th>Trades</th>
                  <th>R / trade</th>
                  <th>Why</th>
                  <th>History replay</th>
                </tr>
              </thead>
              <tbody>
                {q.data.playbook.map((p) => (
                  <tr key={`${p.symbol}:${p.setup}`}>
                    <td>{p.symbol}</td>
                    <td>{p.setup_name}</td>
                    <td>
                      <Badge kind={STATE_KIND[p.state]}>
                        {p.state === "on"
                          ? "TAKING"
                          : p.state === "off"
                            ? "DROPPED"
                            : "LEARNING"}
                      </Badge>
                    </td>
                    <td>{p.trades}</td>
                    <td>{fmtR(p.avg_r)}</td>
                    <td className="small">{p.reason}</td>
                    <td className="small">{histText(p)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Empty>
            No review yet: every setup type is taken while it learns (judged
            after 20 trades each).
          </Empty>
        )}
      </Card>
      <Card title="Journal: why in, why out">
        <div className="idea-filter" role="group" aria-label="Journal symbol">
          {["all", ...(q.data?.books ?? []).map((b) => b.symbol)].map((s) => (
            <button
              key={s}
              type="button"
              className={sym === s ? "primary" : ""}
              aria-pressed={sym === s}
              onClick={() => setSym(s)}
            >
              {s === "all" ? "All" : s}
            </button>
          ))}
        </div>
        {journal.length ? (
          <div className="table-wrap">
            <table data-testid="ap-journal">
              <thead>
                <tr>
                  <th>Closed</th>
                  <th>Trade</th>
                  <th>Why in</th>
                  <th>Stop design</th>
                  <th>Why out</th>
                  <th>Best / worst</th>
                  <th>Result</th>
                </tr>
              </thead>
              <tbody>
                {journal.map((t) => (
                  <tr key={t.id}>
                    <td>{time(t.closed_at)}</td>
                    <td>
                      <b className={t.side === "buy" ? "pos" : "neg"}>
                        {t.side === "buy" ? "BUY" : "SELL"}
                      </b>{" "}
                      {t.symbol}
                      <div className="muted small">
                        {price(t.entry)} → {price(t.exit_price)}
                      </div>
                    </td>
                    <td>
                      <b>{t.setup_name}</b>
                      <div className="muted small">
                        {t.why}
                        {t.context.session
                          ? ` · ${String(t.context.session)}`
                          : ""}
                      </div>
                    </td>
                    <td className="small">
                      {t.plan.stop_method ?? "—"} · {units(t.sl_units, t.unit)}
                      {t.plan.risk_pct ? ` · ${t.plan.risk_pct}%` : ""}
                      {t.plan.risk_atr ? ` · ${t.plan.risk_atr} ATR` : ""}
                    </td>
                    <td className="small">
                      {t.exit_text}
                      {t.lesson && <div className="ap-lesson">{t.lesson}</div>}
                    </td>
                    <td className="small">
                      {fmtR(t.mfe_r)} /{" "}
                      {fmtR(t.mae_r === null ? null : -Number(t.mae_r))}
                    </td>
                    <td className={Number(t.r) >= 0 ? "pos" : "neg"}>
                      <b>{fmtR(t.r)}</b>
                      <div className="small">{usd(t.pnl_usd)}</div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Empty>No closed autopilot trades yet.</Empty>
        )}
      </Card>
    </>
  );
}
