import { useState } from "react";
import { put, type AppConfig, type Dec, type Strategy } from "../api";
import {
  Badge,
  Card,
  Empty,
  ErrorText,
  Modal,
  Tabs,
  toast,
} from "../components/ui";
import { BotAnalysis } from "../components/BotAnalysis";
import { EntryTags } from "../components/EntryTags";
import { QualityBook } from "../components/QualityBook";
import { noTarget } from "../paperStats";
import { BotLeaderboard } from "../components/BotLeaderboard";
import { AutopilotPanel } from "../components/AutopilotPanel";
import { IdeasPanel } from "../components/IdeasPanel";
import { OldYears } from "../components/OldYears";
import { IdeaDesk } from "../components/IdeaDesk";
import { STOPPED, STRATEGY_NAMES, isIdeaStrategy, strategyLabel } from "../strategyNames";
import { Inr } from "../components/Inr";
import { RangeBar, rMultiple, rangeProgress } from "../components/RangeBar";
import { ago, fmt, time, signedUsd } from "../format";
import { useAction, useNow, useFirst, useQuery } from "../hooks";
import { navigate } from "../router";
import { useLive } from "../stream";
import { Link } from "../router";

export type BotMode = "off" | "paper" | "live";

export interface StrategyParams {
  trend_tfs: string[];
  direction: "both" | "long" | "short";
  filter_ema_5m: number;
  entry_ema_3m: number;
  zone_atr: number;
  touch_bars: number;
  trigger_minutes: number;
  min_rr_after_fees: number;
  valid_min: number;
  symbols: string[];
}

/** Numeric settings: label, help, min, max, step. */
export const PARAM_FIELDS: [
  keyof StrategyParams,
  string,
  string,
  number,
  number,
  number,
][] = [
  [
    "filter_ema_5m",
    "5m trend filter EMA",
    "the 5m close must be on the trend's side of this EMA",
    5,
    200,
    1,
  ],
  [
    "entry_ema_3m",
    "3m entry EMA",
    "the pullback target: entries wait for price to come back to it",
    5,
    200,
    1,
  ],
  [
    "zone_atr",
    "Pullback zone depth (x 5m ATR)",
    "deeper than this and the setup is skipped (trend may be failing)",
    0.1,
    3,
    0.1,
  ],
  [
    "touch_bars",
    "Touch within (1m bars)",
    "how recently price must have touched the zone for READY",
    1,
    30,
    1,
  ],
  [
    "trigger_minutes",
    "Trigger candle (minutes)",
    "READY when a closed candle of this size closes back across the entry EMA (3 is steadier than 1)",
    1,
    5,
    1,
  ],
  [
    "min_rr_after_fees",
    "Minimum R:R after fees",
    "setups below this are skipped",
    0.5,
    5,
    0.1,
  ],
  ["valid_min", "Setup valid for (minutes)", "", 5, 60, 1],
];

/** Problems with the settings, or [] (mirrors the server's ranges). */
export function paramErrors(p: StrategyParams): string[] {
  const out: string[] = [];
  for (const [k, label, , min, max] of PARAM_FIELDS) {
    const v = Number(p[k]);
    if (!Number.isFinite(v) || v < min || v > max)
      out.push(`${label}: ${min} to ${max}`);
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
  risk_points?: number | null; // entry to the first stop (the stop itself moves)
  opened_at: string;
  closed_at: string | null;
  exit_price: Dec;
  result: "tp" | "sl" | "trail" | "closed" | "refused" | "cancelled" | null;
  entry_kind?: "market" | "limit";
  filled_at?: string | null;
  expires_at?: string | null;
  pnl_usd: Dec;
  fees_usd: Dec;
  note: string | null;
  strategy?: string;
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
    limit_entries?: boolean;
    limit_wait_min?: number;
    updated_by: string;
    updated_at: string;
    params: StrategyParams;
  };
  param_defaults: StrategyParams;
  symbols_available: string[];
  by_strategy?: Record<
    string,
    { closed: number; wins: number; total_pnl: Dec; open: number }
  >;
  paper: ModeStats;
  live: ModeStats;
  open: BotTrade[];
  trades: BotTrade[];
}

const MODE: Record<BotMode, { kind: string; label: string; hint: string }> = {
  off: { kind: "", label: "OFF", hint: "The pullback bot is off. The others run on their own." },
  paper: {
    kind: "info",
    label: "PAPER",
    hint: "Simulated on live prices. No orders are sent, your account is untouched.",
  },
  live: {
    kind: "critical",
    label: "LIVE",
    hint: "Real orders on Delta, through Risk. Real money.",
  },
};

/** A PAPER (blue) or LIVE (red) badge. */
export function ModeBadge({ mode }: { mode: BotMode | "paper" | "live" }) {
  return <Badge kind={MODE[mode].kind}>{MODE[mode].label}</Badge>;
}

const usd = signedUsd;
const pnlCls = (v: Dec | undefined) =>
  Number(v ?? 0) > 0 ? "pos" : Number(v ?? 0) < 0 ? "neg" : "";

/** Win rate as "60%" or "—". */
export function winRate(s: { closed: number; wins: number }): string {
  return s.closed ? `${Math.round((s.wins / s.closed) * 100)}%` : "—";
}

function Stats({
  title,
  s,
  max,
}: {
  title: string;
  s: ModeStats;
  max: number | null; // null: no daily limit (paper)
}) {
  return (
    <dl className="bot-stats">
      <dt>{title} today</dt>
      <dd>
        {max == null ? `${s.today} trades (no daily limit)` : `${s.today} of ${max} trades`} ·{" "}
        <span className={`inline-inr ${pnlCls(s.today_pnl)}`}>
          {usd(s.today_pnl)} <Inr usd={s.today_pnl} signed />
        </span>
      </dd>
      <dt>{title} all time</dt>
      <dd>
        {s.closed} closed · win {winRate(s)} ·{" "}
        <span className={`inline-inr ${pnlCls(s.total_pnl)}`}>
          {usd(s.total_pnl)} <Inr usd={s.total_pnl} signed />
        </span>
      </dd>
    </dl>
  );
}

/** Dashboard: the bot's mode, today and the open trade. */
/** Seconds since an agent's last heartbeat, or null when it is not reporting (stopped). */
export function heartbeatAge(
  h: Record<string, unknown> | null | undefined,
  now = Date.now() / 1000,
): number | null {
  const ts = Number(h?.ts);
  return h && Number.isFinite(ts) ? Math.max(0, Math.round(now - ts)) : null;
}

/** What is running now: active strategies with their mode, and whether their engine is alive. */
export function RunningNow({
  b,
  compact = false,
}: {
  b: BotStatus;
  compact?: boolean;
}) {
  const list = useQuery<Strategy[]>("/strategies", { pollMs: 30_000 });
  const health = useLive((st) => st.health);
  const engines: Record<string, { label: string; age: number | null }> = {
    setups: {
      label: "bot engine (setups agent)",
      age: heartbeatAge(health.setups),
    },
    strategy_runner: {
      label: "strategy runner",
      age: heartbeatAge(health.strategy_runner),
    },
  };
  const active: { name: string; mode: BotMode; engine: string }[] = [];
  if (b.config.mode !== "off")
    active.push({ name: "pullback", mode: b.config.mode, engine: "setups" });
  for (const s of list.data ?? []) {
    const m = s.has_runner ? runnerMode(s) : "off";
    if (m !== "off")
      active.push({ name: s.name, mode: m, engine: "strategy_runner" });
  }
  const dot = (age: number | null) =>
    age === null ? (
      <span className="neg">● not running</span>
    ) : (
      <span className="pos">● running · checked {age}s ago</span>
    );
  if (compact)
    return (
      <p className="small" data-testid="running-now">
        {active.length ? (
          <>
            Running:{" "}
            {active.map((x, i) => (
              <span key={x.name}>
                {i > 0 && ", "}
                {strategyLabel(x.name)} <ModeBadge mode={x.mode} />
              </span>
            ))}
          </>
        ) : (
          <span className="muted">No strategy is active (all OFF).</span>
        )}
      </p>
    );
  return (
    <div className="running-now" data-testid="running-now">
      <h4>Running now</h4>
      {active.length ? (
        <ul className="list">
          {active.map((x) => (
            <li key={x.name}>
              <b>{strategyLabel(x.name)}</b>{" "}
              <ModeBadge mode={x.mode} />{" "}
              <span className="small">
                {engines[x.engine]?.label}:{" "}
                {dot(engines[x.engine]?.age ?? null)}
              </span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="muted">
          No strategy is active: every strategy is OFF. Turn one on in the
          Strategies tab.
        </p>
      )}
      {active.some((x) => (engines[x.engine]?.age ?? null) === null) && (
        <p className="error small">
          An engine is not reporting: its strategies cannot trade. On the
          server: bash scripts/server.sh status (and up).
        </p>
      )}
    </div>
  );
}

/** Where an open bot trade stands at `price`: R (profit in multiples of the risk), $ (R x the
 * trade's risk) and how far the price is from the stop (0) to the target (1). */
export function tradeLive(
  t: Pick<
    BotTrade,
    "side" | "entry" | "stop_loss" | "take_profit" | "risk_usd" | "risk_points"
  >,
  price: number,
): { r: number; usd: number; progress: number } {
  const dir = t.side === "buy" ? 1 : -1;
  // R against the first stop: a stop moved to the entry would make every winner read 0R
  const stop0 = t.risk_points
    ? Number(t.entry) - dir * t.risk_points
    : Number(t.stop_loss);
  const r = rMultiple(dir, Number(t.entry), stop0, price) ?? 0;
  return {
    r,
    usd: r * Number(t.risk_usd ?? 0),
    progress: rangeProgress(
      dir,
      Number(t.stop_loss),
      Number(t.take_profit),
      price,
    ),
  };
}

const RESULT: Record<string, { icon: string; label: string }> = {
  tp: { icon: "✓", label: "target" },
  sl: { icon: "✗", label: "stop" },
  closed: { icon: "■", label: "closed" },
  refused: { icon: "⊘", label: "refused" },
  cancelled: { icon: "○", label: "limit not filled" },
};

/** A limit entry still waiting for its fill. */
export function isWaiting(t: BotTrade): boolean {
  return t.entry_kind === "limit" && !t.filled_at && !t.closed_at;
}

function OpenTrade({ t }: { t: BotTrade }) {
  const mark = useLive((s) => s.marks[t.symbol]?.price);
  const waiting = isWaiting(t);
  const now = useNow(15_000);
  const live = mark && !waiting ? tradeLive(t, mark) : null;
  const long = t.side === "buy";
  return (
    <div className="bot-open" data-testid="bot-open">
      <div className="bot-open-head">
        <span>
          <ModeBadge mode={t.mode} />{" "}
          <b className={long ? "pos" : "neg"}>{long ? "LONG" : "SHORT"}</b>{" "}
          {t.size} {t.symbol} @ {fmt(t.entry)}
        </span>
        {waiting && (
          <span className="small" data-testid="bot-waiting">
            <Badge kind="info">LIMIT</Badge> waiting for {fmt(t.entry)}
            {t.expires_at &&
              ` · cancels in ${Math.max(0, Math.ceil((Date.parse(t.expires_at) - now) / 60_000))} min`}
          </span>
        )}
        {live && (
          <b className={pnlCls(live.usd)}>
            {usd(live.usd)}{" "}
            <span className="small">
              ({live.r >= 0 ? "+" : "−"}
              {Math.abs(live.r).toFixed(2)}R)
            </span>
            <span className="inline-inr">
              <Inr usd={live.usd} signed />
            </span>
          </b>
        )}
      </div>
      {noTarget(t.entry, t.take_profit) ? (
        <p className="small muted" data-testid="bot-no-target">
          <span className="neg">SL {fmt(t.stop_loss)}</span>
          {Number(t.stop_loss) === Number(t.entry) && " (break-even)"} · no fixed
          target: the stop follows the price
        </p>
      ) : (
        <RangeBar
          dir={long ? 1 : -1}
          entry={Number(t.entry)}
          sl={Number(t.stop_loss)}
          tp={Number(t.take_profit)}
          price={mark ?? null}
          fmt={(v) => fmt(v)}
        />
      )}
    </div>
  );
}

/** Dashboard: the bot at a glance (mode, today, open trades live, last results). */
export function BotCard() {
  const q = useQuery<BotStatus>("/bot?limit=30", { pollMs: 30_000 });
  const b = q.data;
  const s = b ? (b.config.mode === "live" ? b.live : b.paper) : null;
  const recent = (b?.trades ?? [])
    .filter(
      (t) =>
        t.closed_at &&
        t.result !== "refused" &&
        t.result !== "cancelled" &&
        !isIdeaStrategy(t.strategy ?? "") &&
        t.strategy !== "autopilot" &&
        t.strategy !== "jarvis", // the idea types, the autopilot and Jarvis have their own screens
    )
    .slice(0, 3);
  return (
    <Card title="Auto-trading bot" actions={<Link to="/bot">Details →</Link>}>
      <ErrorText error={q.error} />
      {b && <RunningNow b={b} compact />}
      {b && s && (
        <>
          <p className={`bot-banner ${b.config.mode}`}>
            <ModeBadge mode={b.config.mode} /> {MODE[b.config.mode].hint}
          </p>
          <div className="bot-tiles" data-testid="bot-tiles">
            <div>
              <span className="small muted">Today</span>
              <b className={pnlCls(s.today_pnl)}>{usd(s.today_pnl)}</b>
              <Inr usd={s.today_pnl} signed />
              <span
                className="bot-dots"
                aria-label={`${s.today} of ${b.config.max_trades_day} trades today`}
              >
                {Array.from({ length: b.config.max_trades_day }, (_, i) => (
                  <i key={i} className={i < s.today ? "used" : ""} />
                ))}
                <span className="small muted">
                  {" "}
                  {s.today}/{b.config.max_trades_day}
                </span>
              </span>
            </div>
            <div>
              <span className="small muted">All time</span>
              <b className={pnlCls(s.total_pnl)}>{usd(s.total_pnl)}</b>
              <Inr usd={s.total_pnl} signed />
              <span className="small muted">{s.closed} closed</span>
            </div>
            <div>
              <span className="small muted">Win rate</span>
              <b>{winRate(s)}</b>
              <span className="small muted">
                {s.wins} of {s.closed}
              </span>
            </div>
          </div>
          {b.open.map((t) => (
            <OpenTrade key={t.id} t={t} />
          ))}
          {recent.length > 0 && (
            <ul className="bot-recent">
              {recent.map((t) => (
                <li key={t.id}>
                  <span className={`bot-res ${t.result ?? ""}`}>
                    {RESULT[t.result ?? "closed"]?.icon}
                  </span>
                  <span>
                    {t.side === "buy" ? "LONG" : "SHORT"} {t.symbol}{" "}
                    <span className="small muted">
                      {RESULT[t.result ?? "closed"]?.label} · {ago(t.closed_at)}
                    </span>
                  </span>
                  <b className={`inline-inr ${pnlCls(t.pnl_usd)}`}>
                    {usd(t.pnl_usd)}
                    <Inr usd={t.pnl_usd} signed />
                  </b>
                </li>
              ))}
            </ul>
          )}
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
        <Modal
          title="Switch the bot to LIVE?"
          danger
          onClose={() => setAskLive(false)}
        >
          <p>
            The bot will place <b>real orders</b> on Delta by itself (market
            orders with stop-loss and take-profit), up to $
            {fmt(b.config.risk_usd)} risk per trade and{" "}
            {b.config.max_trades_day} trades a day. Every order still goes
            through Risk.
          </p>
          <p className="muted small">
            You will be asked to confirm with your passkey or authenticator
            code.
          </p>
          <div className="row">
            <button
              className="danger"
              disabled={a.busy}
              onClick={() => void set("live")}
            >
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

function EntriesForm({ b, onDone }: { b: BotStatus; onDone: () => void }) {
  const [on, setOn] = useState(!!b.config.limit_entries);
  const [mins, setMins] = useState(String(b.config.limit_wait_min ?? 15));
  const a = useAction();
  const changed =
    on !== !!b.config.limit_entries ||
    Number(mins) !== (b.config.limit_wait_min ?? 15);
  const save = () =>
    a.run(async () => {
      await put("/bot/config", {
        limit_entries: on,
        limit_wait_min: Number(mins),
      });
      toast("ok", "Bot entries saved");
      onDone();
    });
  return (
    <div className="bot-entries">
      <label className="check">
        <input
          type="checkbox"
          checked={on}
          onChange={(e) => setOn(e.target.checked)}
          aria-label="Limit entries"
        />
        Also take WAIT setups with a limit order at the entry
      </label>
      <p className="small muted">
        READY setups enter at market. With this on, a WAIT setup whose price is
        still away from the entry gets a limit order there (stop-loss and
        take-profit attached), so the pullback fills it at a better price. Not
        filled in time, it is cancelled and does not count as a trade. Turning
        it on for a live bot asks for your code.
      </p>
      <div className="row">
        <label>
          Cancel if not filled after (min)
          <input
            inputMode="numeric"
            value={mins}
            onChange={(e) => setMins(e.target.value)}
            aria-label="Limit wait minutes"
            disabled={!on}
          />
        </label>
        <button
          type="button"
          disabled={
            a.busy || !changed || !(Number(mins) >= 1 && Number(mins) <= 120)
          }
          onClick={() => void save()}
        >
          Save entries
        </button>
      </div>
      <ErrorText error={a.error} />
    </div>
  );
}

function CapsForm({ b, onDone }: { b: BotStatus; onDone: () => void }) {
  const [risk, setRisk] = useState(String(b.config.risk_usd ?? ""));
  const [trades, setTrades] = useState(String(b.config.max_trades_day));
  const a = useAction();
  const save = () =>
    a.run(async () => {
      await put("/bot/config", {
        risk_usd: risk,
        max_trades_day: Number(trades),
      });
      toast("ok", "Bot caps saved");
      onDone();
    });
  return (
    <div className="row bot-caps">
      <label>
        Risk per trade ($)
        <input
          inputMode="decimal"
          value={risk}
          onChange={(e) => setRisk(e.target.value)}
          aria-label="Risk per trade"
        />
      </label>
      <label>
        Trades per day
        <input
          inputMode="numeric"
          value={trades}
          onChange={(e) => setTrades(e.target.value)}
          aria-label="Trades per day"
        />
      </label>
      <button
        type="button"
        disabled={a.busy || !(Number(risk) > 0) || !(Number(trades) >= 0)}
        onClick={() => void save()}
      >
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
  const toggle = (list: string[], v: string) =>
    list.includes(v) ? list.filter((x) => x !== v) : [...list, v];
  return (
    <Card title="Strategy: trend-following pullback">
      <p className="small muted">
        Used by the bot and by the setups (/entry and the posted ones). Trades
        only when the trend timeframes agree, enters on a pullback to the 3m
        EMA. Stop-loss and take-profit come from the Risk page.{" "}
        {b.config.mode === "live"
          ? "The bot is LIVE: saving asks you to confirm."
          : "Saving takes effect within a minute."}
      </p>
      <fieldset>
        <legend>Trend timeframes (must agree)</legend>
        {["15m", "1h", "4h", "1d"].map((tf) => (
          <label key={tf} className="check">
            <input
              type="checkbox"
              checked={p.trend_tfs.includes(tf)}
              onChange={() =>
                setP({ ...p, trend_tfs: toggle(p.trend_tfs, tf) })
              }
            />{" "}
            {tf}
          </label>
        ))}
      </fieldset>
      <fieldset>
        <legend>Direction</legend>
        {(["both", "long", "short"] as const).map((d) => (
          <label key={d} className="check">
            <input
              type="radio"
              name="direction"
              checked={p.direction === d}
              onChange={() => setP({ ...p, direction: d })}
            />{" "}
            {d === "both"
              ? "Long and short"
              : d === "long"
                ? "Long only"
                : "Short only"}
          </label>
        ))}
      </fieldset>
      <fieldset>
        <legend>Symbols (none ticked = all)</legend>
        {b.symbols_available.map((sym) => (
          <label key={sym} className="check">
            <input
              type="checkbox"
              checked={p.symbols.includes(sym)}
              onChange={() => setP({ ...p, symbols: toggle(p.symbols, sym) })}
            />{" "}
            {sym}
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
        <button
          className="primary"
          disabled={!changed || errors.length > 0 || a.busy}
          onClick={() => void save(p)}
        >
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

/** Display names (the code name stays the same). */
export { STRATEGY_NAMES }; // the shared names (src/strategyNames.ts)

/** A runner strategy's state as the library's mode. */
export function runnerMode(s: Pick<Strategy, "state" | "paused">): BotMode {
  if (s.paused) return "off";
  if (s.state === "paper") return "paper";
  if (s.state === "live" || s.state === "live_small") return "live";
  return "off";
}

function ModeButtons({
  mode,
  busy,
  onPick,
}: {
  mode: BotMode;
  busy: boolean;
  onPick: (m: BotMode) => void;
}) {
  return (
    <div className="bot-modes" role="group" aria-label="Mode">
      {(["off", "paper", "live"] as BotMode[]).map((m) => (
        <button
          key={m}
          type="button"
          className={mode === m ? `on ${m}` : ""}
          disabled={busy || mode === m}
          onClick={() => onPick(m)}
        >
          {MODE[m].label}
        </button>
      ))}
    </div>
  );
}

function RunnerStrategy({
  s,
  stats,
  live,
  onDone,
}: {
  s: Strategy;
  stats?: NonNullable<BotStatus["by_strategy"]>[string];
  live: boolean;
  onDone: () => void;
}) {
  const a = useAction();
  const [askLive, setAskLive] = useState(false);
  const mode = runnerMode(s);
  const pick = (m: BotMode) =>
    m === "live"
      ? setAskLive(true)
      : a.run(async () => {
          await put(
            `/strategies/${s.name}/state`,
            m === "off" ? { paused: true } : { state: "paper", paused: false },
          );
          toast("ok", `${strategyLabel(s.name)}: ${MODE[m].label}`);
          onDone();
        });
  const goLive = () =>
    a.run(async () => {
      await put(`/strategies/${s.name}/state`, {
        state: "live",
        paused: false,
      });
      toast("ok", `${strategyLabel(s.name)}: LIVE`);
      setAskLive(false);
      onDone();
    });
  return (
    <Card
      title={strategyLabel(s.name)}
      actions={
        <button
          className="small"
          onClick={() => navigate(`/strategies/${s.name}`)}
        >
          Settings & backtest →
        </button>
      }
    >
      {s.description && <p className="small muted">{s.description}</p>}
      <ModeButtons mode={mode} busy={a.busy} onPick={pick} />
      <p className="small muted">
        {mode === "paper"
          ? live
            ? "Paper: simulated on live prices, no orders (results below)."
            : "Paper: trades the testnet (demo) exchange."
          : mode === "live"
            ? "LIVE: real orders through Risk, sized by its own risk % setting."
            : "Off: takes no new trades (a position it holds is still looked after)."}
        {stats
          ? ` Paper results: ${stats.closed} closed, win ${winRate(stats)}, ${usd(stats.total_pnl)}.`
          : ""}
      </p>
      <ErrorText error={a.error} />
      {askLive && (
        <Modal
          title={`Switch ${strategyLabel(s.name)} to LIVE?`}
          danger
          onClose={() => setAskLive(false)}
        >
          <p>
            It will place <b>real orders</b> on Delta by itself, through Risk,
            sized by its own settings. Only one strategy may trade a symbol at a
            time.
          </p>
          <p className="muted small">
            You will be asked to confirm with your passkey or authenticator
            code.
          </p>
          <div className="row">
            <button
              className="danger"
              disabled={a.busy}
              onClick={() => void goLive()}
            >
              Go live
            </button>
            <button onClick={() => setAskLive(false)}>Cancel</button>
          </div>
          <ErrorText error={a.error} />
        </Modal>
      )}
    </Card>
  );
}

function StrategyLibrary({ b, onDone }: { b: BotStatus; onDone: () => void }) {
  const list = useQuery<Strategy[]>("/strategies", { pollMs: 30_000 });
  const cfg = useQuery<AppConfig>("/app-config");
  const [open, setOpen] = useState(false);
  const live = cfg.data ? cfg.data.env !== "testnet" : true;
  const pb = b.by_strategy?.pullback;
  const [showAll, setShowAll] = useState(false);
  const runners = list.data?.filter((s) => s.has_runner) ?? [];
  const first = useFirst(list.data);
  const isStopped = (s: Strategy) =>
    STOPPED.includes(s.name) && s.paused && !!first?.find((x) => x.name === s.name)?.paused;
  const firstMode = useFirst(b.config.mode);
  const pullbackOff = b.config.mode === "off" && firstMode === "off";
  const stopped = runners.filter(isStopped).length + (pullbackOff ? 1 : 0);
  return (
    <>
      {(showAll || !pullbackOff) && <Card
        title={STRATEGY_NAMES.pullback}
        actions={
          <button className="small" onClick={() => setOpen((o) => !o)}>
            {open ? "Hide settings" : "Pullback settings"}
          </button>
        }
      >
        <p className="small muted">
          Trend-following pullback: trades when the trend timeframes agree,
          enters on a pullback to the 3m EMA. Uses the bot caps (risk per trade,
          trades per day).
          {pb
            ? ` Paper results: ${pb.closed} closed, win ${winRate(pb)}, ${usd(pb.total_pnl)}.`
            : ""}
        </p>
        <ModeControls b={b} onDone={onDone} />
      </Card>}
      {open && (showAll || !pullbackOff) && (
        <StrategySettings
          key={JSON.stringify(b.config.params)}
          b={b}
          onDone={onDone}
        />
      )}
      <ErrorText error={list.error} />
      {runners
        .filter((s) => showAll || !isStopped(s))
        .map((s) => (
          <RunnerStrategy
            key={s.name}
            s={s}
            stats={b.by_strategy?.[s.name]}
            live={live}
            onDone={() => {
              list.reload();
              onDone();
            }}
          />
        ))}
      {stopped > 0 && (
        <Card title="Stopped bots">
          <p className="small muted">
            {stopped} bots are off and folded away: they lost, did not hold in the long tests, or were not worth
            testing. Their history stays on Analysis.
          </p>
          <button className="small" onClick={() => setShowAll((v) => !v)}>
            {showAll ? "Hide" : "Show"} stopped bots
          </button>
        </Card>
      )}
    </>
  );
}

const BOT_TABS = [
  ["overview", "Overview"],
  ["strategies", "Strategies"],
  ["trades", "Trades"],
  ["analysis", "Analysis"],
  ["ideas", "Ideas"],
  ["desk", "Claude's ideas"],
  ["autopilot", "Autopilot"],
] as const;

export function BotPage() {
  const q = useQuery<BotStatus>("/bot?limit=200", { pollMs: 30_000 });
  const b = q.data;
  const firstMode = useFirst(b?.config.mode);
  const [tab, setTab] = useState<(typeof BOT_TABS)[number][0]>("overview");
  return (
    <>
      <Tabs tabs={BOT_TABS} value={tab} onChange={setTab} />
      <div className="grid">
        {tab === "strategies" && b && (
          <StrategyLibrary b={b} onDone={q.reload} />
        )}
        {tab === "overview" && <QualityBook />}
        {tab === "overview" && <OldYears />}
        {tab === "overview" && <EntryTags />}
        {tab === "overview" && <BotLeaderboard />}
        {tab === "autopilot" && <AutopilotPanel />}
        {tab === "desk" && <IdeaDesk />}
        {tab === "ideas" && (
          <>
            <BotLeaderboard initialGroup="ideas" />
            <IdeasPanel stats={b?.by_strategy} />
          </>
        )}
        {tab === "overview" && (
          <Card title="Auto-trading bot">
            <ErrorText error={q.error} />
            {b && (
              <>
                <RunningNow b={b} />
                <details open={b.config.mode !== "off" || firstMode !== "off"}>
                <summary>
                  Pullback (bot): {b.config.mode === "off" ? "stopped" : b.config.mode} · its settings and caps
                </summary>
                <p className={`bot-banner big ${b.config.mode}`}>
                  <ModeBadge mode={b.config.mode} /> {MODE[b.config.mode].hint}
                </p>
                <p className="small muted">
                  Caps: ${fmt(b.config.risk_usd)} risk per trade ·{" "}
                  {b.config.max_trades_day} trades a day live (paper: no limit)
                  · confirmed (READY)
                  entries · one trade per symbol · your Risk page daily loss ·
                  nothing while the kill switch is on. Strategy: trend-following
                  pullback (1h + 4h trend, entry on the 3m EMA 20). Changed{" "}
                  {time(b.config.updated_at)} by {b.config.updated_by}.
                </p>
                <Stats title="Paper" s={b.paper} max={null} />
                <Stats title="Live" s={b.live} max={b.config.max_trades_day} />
                <ModeControls b={b} onDone={q.reload} />
                <CapsForm
                  key={`${String(b.config.risk_usd)}-${b.config.max_trades_day}`}
                  b={b}
                  onDone={q.reload}
                />
                <EntriesForm
                  key={`${String(b.config.limit_entries)}-${b.config.limit_wait_min}`}
                  b={b}
                  onDone={q.reload}
                />
                <p className="small muted">
                  Also from Mattermost: /bot off · /bot paper · /bot live (code)
                  · /bot risk 5 (risk $5 a trade) · /bot trades 3 (3 live trades a day).
                </p>
                </details>
              </>
            )}
          </Card>
        )}
        {tab === "analysis" && <BotAnalysis />}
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
                          <span className={t.side === "buy" ? "pos" : "neg"}>
                            {t.side === "buy" ? "LONG" : "SHORT"}
                          </span>{" "}
                          {t.size} {t.symbol}
                          <div className="muted small">
                            {strategyLabel(t.strategy ?? "pullback")}
                          </div>
                        </td>
                        <td className="num">{fmt(t.entry)}</td>
                        <td className="num small">
                          {fmt(t.stop_loss)} /{" "}
                          {noTarget(t.entry, t.take_profit)
                            ? "none"
                            : fmt(t.take_profit)}
                        </td>
                        <td className="small">
                          {t.result === null
                            ? isWaiting(t)
                              ? "limit waiting"
                              : "open"
                            : {
                                tp: "take-profit",
                                sl: "stop-loss",
                                trail: "trailing stop",
                                closed: "closed",
                                refused: "refused",
                                cancelled: "limit not filled",
                              }[t.result]}
                          {t.entry_kind === "limit" ? " · limit entry" : ""}
                          {t.note ? ` · ${t.note}` : ""}
                        </td>
                        <td className={`num ${pnlCls(t.pnl_usd)}`}>
                          {t.pnl_usd === null ? "—" : usd(t.pnl_usd)}
                        </td>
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
