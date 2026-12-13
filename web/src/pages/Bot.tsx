import { useState } from "react";
import { put, type Dec } from "../api";
import { Badge, Card, Empty, ErrorText, Modal, Tabs, toast } from "../components/ui";
import { fmt, time } from "../format";
import { useAction, useQuery } from "../hooks";
import { Link } from "../router";

export type BotMode = "off" | "paper" | "live";

export interface StrategyParams {
  trend_tfs: string[];
  direction: "both" | "long" | "short";
  filter_ema_5m: number;
  entry_ema_3m: number;
  zone_atr: number;
  touch_bars: number;
  min_rr_after_fees: number;
  valid_min: number;
  symbols: string[];
}

/** Numeric settings: label, help, min, max, step. */
export const PARAM_FIELDS: [keyof StrategyParams, string, string, number, number, number][] = [
  ["filter_ema_5m", "5m trend filter EMA", "the 5m close must be on the trend's side of this EMA", 5, 200, 1],
  ["entry_ema_3m", "3m entry EMA", "the pullback target: entries wait for price to come back to it", 5, 200, 1],
  ["zone_atr", "Pullback zone depth (x 5m ATR)", "deeper than this and the setup is skipped (trend may be failing)", 0.1, 3, 0.1],
  ["touch_bars", "Touch within (1m bars)", "how recently price must have touched the zone for READY", 1, 30, 1],
  ["min_rr_after_fees", "Minimum R:R after fees", "setups below this are skipped", 0.5, 5, 0.1],
  ["valid_min", "Setup valid for (minutes)", "", 5, 60, 1],
];

/** Problems with the settings, or [] (mirrors the server's ranges). */
export function paramErrors(p: StrategyParams): string[] {
  const out: string[] = [];
  for (const [k, label, , min, max] of PARAM_FIELDS) {
    const v = Number(p[k]);
    if (!Number.isFinite(v) || v < min || v > max) out.push(`${label}: ${min} to ${max}`);
  }
  if (!p.trend_tfs.length) out.push("Pick at least one trend timeframe");
  return out;
}

export interface BotTrade {
  id: number;
  mode: "paper" | "live";
  symbol: string;
  side: "buy" | "sell";
  size: number;
  entry: Dec;
  stop_loss: Dec;
  take_profit: Dec;
  risk_usd: Dec;
  opened_at: string;
  closed_at: string | null;
  exit_price: Dec;
  result: "tp" | "sl" | "closed" | "refused" | null;
  pnl_usd: Dec;
  fees_usd: Dec;
  note: string | null;
}
interface ModeStats {
  today: number;
  today_pnl: Dec;
  closed: number;
  wins: number;
  total_pnl: Dec;
}
export interface BotStatus {
  config: {
    mode: BotMode;
    risk_usd: Dec;
    max_trades_day: number;
    updated_by: string;
    updated_at: string;
    params: StrategyParams;
  };
  param_defaults: StrategyParams;
  symbols_available: string[];
  paper: ModeStats;
  live: ModeStats;
  open: BotTrade[];
  trades: BotTrade[];
}

const MODE: Record<BotMode, { kind: string; label: string; hint: string }> = {
  off: { kind: "", label: "OFF", hint: "The bot takes no trades." },
  paper: { kind: "info", label: "PAPER", hint: "Simulated on live prices. No orders are sent, your account is untouched." },
  live: { kind: "critical", label: "LIVE", hint: "Real orders on Delta, through Risk. Real money." },
};

/** A PAPER (blue) or LIVE (red) badge. */
export function ModeBadge({ mode }: { mode: BotMode | "paper" | "live" }) {
  return <Badge kind={MODE[mode].kind}>{MODE[mode].label}</Badge>;
}

const usd = (v: Dec | undefined) => {
  const n = Number(v ?? 0);
  return `${n >= 0 ? "+" : "−"}$${Math.abs(n).toFixed(2)}`;
};
const pnlCls = (v: Dec | undefined) => (Number(v ?? 0) > 0 ? "pos" : Number(v ?? 0) < 0 ? "neg" : "");

/** Win rate as "60%" or "—". */
export function winRate(s: { closed: number; wins: number }): string {
  return s.closed ? `${Math.round((s.wins / s.closed) * 100)}%` : "—";
}

function Stats({ title, s, max }: { title: string; s: ModeStats; max: number }) {
  return (
    <dl className="bot-stats">
      <dt>{title} today</dt>
      <dd>
        {s.today} of {max} trades · <span className={pnlCls(s.today_pnl)}>{usd(s.today_pnl)}</span>
      </dd>
      <dt>{title} all time</dt>
      <dd>
        {s.closed} closed · win {winRate(s)} · <span className={pnlCls(s.total_pnl)}>{usd(s.total_pnl)}</span>
      </dd>
    </dl>
  );
}

/** Dashboard: the bot's mode, today and the open trade. */
export function BotCard() {
  const q = useQuery<BotStatus>("/bot?limit=1", { pollMs: 30_000 });
  const b = q.data;
  return (
    <Card title="Auto-trading bot" actions={<Link to="/bot">Details →</Link>}>
      <ErrorText error={q.error} />
      {b && (
        <>
          <p className={`bot-banner ${b.config.mode}`}>
            <ModeBadge mode={b.config.mode} /> {MODE[b.config.mode].hint}
          </p>
          <Stats title={b.config.mode === "live" ? "Live" : "Paper"} s={b.config.mode === "live" ? b.live : b.paper} max={b.config.max_trades_day} />
          {b.open.map((t) => (
            <p key={t.id} className="small">
              <ModeBadge mode={t.mode} /> open: {t.side === "buy" ? "LONG" : "SHORT"} {t.size} {t.symbol} @ {fmt(t.entry)}
            </p>
          ))}
        </>
      )}
    </Card>
  );
}

function ModeControls({ b, onDone }: { b: BotStatus; onDone: () => void }) {
  const a = useAction();
  const [askLive, setAskLive] = useState(false);
  const set = (mode: BotMode) =>
    a.run(async () => {
      await put("/bot/config", { mode });
      toast("ok", `Bot: ${MODE[mode].label}`);
      setAskLive(false);
      onDone();
    });
  return (
    <>
      <div className="bot-modes" role="group" aria-label="Bot mode">
        {(["off", "paper", "live"] as BotMode[]).map((m) => (
          <button
            key={m}
            type="button"
            className={`${b.config.mode === m ? `on ${m}` : ""}`}
            disabled={a.busy || b.config.mode === m}
            onClick={() => (m === "live" ? setAskLive(true) : void set(m))}
          >
            {MODE[m].label}
          </button>
        ))}
      </div>
      <ErrorText error={a.error} />
      {askLive && (
        <Modal title="Switch the bot to LIVE?" danger onClose={() => setAskLive(false)}>
          <p>
            The bot will place <b>real orders</b> on Delta by itself (market orders with stop-loss and take-profit), up to $
            {fmt(b.config.risk_usd)} risk per trade and {b.config.max_trades_day} trades a day. Every order still goes through Risk.
          </p>
          <p className="muted small">You will be asked to confirm with your passkey or authenticator code.</p>
          <div className="row">
            <button className="danger" disabled={a.busy} onClick={() => void set("live")}>
              Go live
            </button>
            <button onClick={() => setAskLive(false)}>Cancel</button>
          </div>
          <ErrorText error={a.error} />
        </Modal>
      )}
    </>
  );
}

function CapsForm({ b, onDone }: { b: BotStatus; onDone: () => void }) {
  const [risk, setRisk] = useState(String(b.config.risk_usd ?? ""));
  const [trades, setTrades] = useState(String(b.config.max_trades_day));
  const a = useAction();
  const save = () =>
    a.run(async () => {
      await put("/bot/config", { risk_usd: risk, max_trades_day: Number(trades) });
      toast("ok", "Bot caps saved");
      onDone();
    });
  return (
    <div className="row bot-caps">
      <label>
        Risk per trade ($)
        <input inputMode="decimal" value={risk} onChange={(e) => setRisk(e.target.value)} aria-label="Risk per trade" />
      </label>
      <label>
        Trades per day
        <input inputMode="numeric" value={trades} onChange={(e) => setTrades(e.target.value)} aria-label="Trades per day" />
      </label>
      <button type="button" disabled={a.busy || !(Number(risk) > 0) || !(Number(trades) >= 0)} onClick={() => void save()}>
        Save caps
      </button>
      <ErrorText error={a.error} />
    </div>
  );
}

function StrategySettings({ b, onDone }: { b: BotStatus; onDone: () => void }) {
  const [p, setP] = useState<StrategyParams>(b.config.params);
  const a = useAction();
  const errors = paramErrors(p);
  const changed = JSON.stringify(p) !== JSON.stringify(b.config.params);
  const save = (next: StrategyParams) =>
    a.run(async () => {
      await put("/bot/config", { params: next });
      toast("ok", "Strategy settings saved");
      onDone();
    });
  const toggle = (list: string[], v: string) => (list.includes(v) ? list.filter((x) => x !== v) : [...list, v]);
  return (
    <Card title="Strategy: trend-following pullback">
      <p className="small muted">
        Used by the bot and by the setups (/entry and the posted ones). Trades only when the trend timeframes agree, enters on a
        pullback to the 3m EMA. Stop-loss and take-profit come from the Risk page.{" "}
        {b.config.mode === "live" ? "The bot is LIVE: saving asks you to confirm." : "Saving takes effect within a minute."}
      </p>
      <fieldset>
        <legend>Trend timeframes (must agree)</legend>
        {["15m", "1h", "4h", "1d"].map((tf) => (
          <label key={tf} className="check">
            <input type="checkbox" checked={p.trend_tfs.includes(tf)} onChange={() => setP({ ...p, trend_tfs: toggle(p.trend_tfs, tf) })} />{" "}
            {tf}
          </label>
        ))}
      </fieldset>
      <fieldset>
        <legend>Direction</legend>
        {(["both", "long", "short"] as const).map((d) => (
          <label key={d} className="check">
            <input type="radio" name="direction" checked={p.direction === d} onChange={() => setP({ ...p, direction: d })} />{" "}
            {d === "both" ? "Long and short" : d === "long" ? "Long only" : "Short only"}
          </label>
        ))}
      </fieldset>
      <fieldset>
        <legend>Symbols (none ticked = all)</legend>
        {b.symbols_available.map((sym) => (
          <label key={sym} className="check">
            <input type="checkbox" checked={p.symbols.includes(sym)} onChange={() => setP({ ...p, symbols: toggle(p.symbols, sym) })} /> {sym}
          </label>
        ))}
      </fieldset>
      <div className="bot-params">
        {PARAM_FIELDS.map(([k, label, help, min, max, step]) => (
          <label key={k}>
            {label}
            <input
              type="number"
              min={min}
              max={max}
              step={step}
              value={String(p[k])}
              aria-label={label}
              onChange={(e) => setP({ ...p, [k]: Number(e.target.value) })}
            />
            {help && <span className="muted small">{help}</span>}
          </label>
        ))}
      </div>
      {errors.map((e) => (
        <p key={e} className="error small">
          {e}
        </p>
      ))}
      <div className="row">
        <button className="primary" disabled={!changed || errors.length > 0 || a.busy} onClick={() => void save(p)}>
          Save settings
        </button>
        <button disabled={a.busy} onClick={() => setP(b.config.params)}>
          Undo changes
        </button>
        <button disabled={a.busy} onClick={() => setP(b.param_defaults)}>
          Defaults
        </button>
      </div>
      <ErrorText error={a.error} />
    </Card>
  );
}

const BOT_TABS = [
  ["overview", "Overview"],
  ["strategy", "Strategy"],
  ["trades", "Trades"],
] as const;

export function BotPage() {
  const q = useQuery<BotStatus>("/bot?limit=200", { pollMs: 30_000 });
  const b = q.data;
  const [tab, setTab] = useState<(typeof BOT_TABS)[number][0]>("overview");
  return (
    <>
      <Tabs tabs={BOT_TABS} value={tab} onChange={setTab} />
      <div className="grid">
      {tab === "strategy" && b && <StrategySettings key={JSON.stringify(b.config.params)} b={b} onDone={q.reload} />}
      {tab === "overview" && (
      <Card title="Auto-trading bot">
        <ErrorText error={q.error} />
        {b && (
          <>
            <p className={`bot-banner big ${b.config.mode}`}>
              <ModeBadge mode={b.config.mode} /> {MODE[b.config.mode].hint}
            </p>
            <p className="small muted">
              Caps: ${fmt(b.config.risk_usd)} risk per trade · {b.config.max_trades_day} trades a day · confirmed (READY) entries · one
              trade per symbol · your Risk page daily loss · nothing while the kill switch is on. Strategy: trend-following
              pullback (1h + 4h trend, entry on the 3m EMA 20). Changed {time(b.config.updated_at)} by {b.config.updated_by}.
            </p>
            <Stats title="Paper" s={b.paper} max={b.config.max_trades_day} />
            <Stats title="Live" s={b.live} max={b.config.max_trades_day} />
            <ModeControls b={b} onDone={q.reload} />
            <CapsForm key={`${String(b.config.risk_usd)}-${b.config.max_trades_day}`} b={b} onDone={q.reload} />
            <p className="small muted">
              Also from Mattermost: /bot off · /bot paper · /bot live (code) · /bot risk N · /bot trades N.
            </p>
          </>
        )}
      </Card>
      )}
      {tab === "trades" && (
      <Card title="Trades">
        {b?.trades.length ? (
          <div className="scroll">
            <table data-testid="bot-trades">
              <thead>
                <tr>
                  <th>Opened</th>
                  <th />
                  <th>Trade</th>
                  <th className="num">Entry</th>
                  <th className="num">SL / TP</th>
                  <th>Result</th>
                  <th className="num">PnL</th>
                </tr>
              </thead>
              <tbody>
                {b.trades.map((t) => (
                  <tr key={t.id}>
                    <td className="small">{time(t.opened_at)}</td>
                    <td>
                      <ModeBadge mode={t.mode} />
                    </td>
                    <td>
                      <span className={t.side === "buy" ? "pos" : "neg"}>{t.side === "buy" ? "LONG" : "SHORT"}</span> {t.size}{" "}
                      {t.symbol}
                    </td>
                    <td className="num">{fmt(t.entry)}</td>
                    <td className="num small">
                      {fmt(t.stop_loss)} / {fmt(t.take_profit)}
                    </td>
                    <td className="small">
                      {t.result === null ? "open" : { tp: "take-profit", sl: "stop-loss", closed: "closed", refused: "refused" }[t.result]}
                      {t.note ? ` · ${t.note}` : ""}
                    </td>
                    <td className={`num ${pnlCls(t.pnl_usd)}`}>{t.pnl_usd === null ? "—" : usd(t.pnl_usd)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Empty>No bot trades yet.</Empty>
        )}
      </Card>
      )}
      </div>
    </>
  );
}
