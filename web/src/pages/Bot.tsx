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
import { PaperQuality } from "../components/PaperQuality";
import { QualityBook } from "../components/QualityBook";
import { noTarget } from "../paperStats";
import { BotJourney } from "../components/BotJourney";
import { BotLeaderboard } from "../components/BotLeaderboard";
import { IdeasPanel } from "../components/IdeasPanel";
import { OldYears } from "../components/OldYears";
import { IdeaDesk } from "../components/IdeaDesk";
import { STRATEGY_NAMES, isIdeaStrategy, strategyLabel } from "../strategyNames";
import { Inr } from "../components/Inr";
import { RangeBar, rMultiple, rangeProgress } from "../components/RangeBar";
import { ago, fmt, time, signedUsd } from "../format";
import { useAction, useNow, useQuery } from "../hooks";
import { navigate } from "../router";
import { useLive } from "../stream";
import { Link } from "../router";

export type BotMode = "off" | "paper" | "live";

export interface StrategyParams {
  trend_tfs: string[];
  direction: "both" | "long" | "short";
  filter_ema: number;
  entry_ema: number;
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
    "filter_ema",
    "15m trend filter EMA",
    "the 15m close must be on the trend's side of this EMA",
    5,
    200,
    1,
  ],
  [
    "entry_ema",
    "7m entry EMA",
    "the pullback target: entries wait for price to come back to it",
    5,
    200,
    1,
  ],
  [
    "zone_atr",
    "Pullback zone depth (x 7m ATR)",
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
    "READY when a closed candle of this size closes back across the entry EMA (7 = your chart)",
    5,
    30,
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
    risk_usd: Dec; // risked per paper trade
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
  off: { kind: "", label: "OFF", hint: "Takes no new trades." },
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

/** Seconds since an agent's last heartbeat, or null when it is not reporting (stopped). */
export function heartbeatAge(
  h: Record<string, unknown> | null | undefined,
  now = Date.now() / 1000,
): number | null {
  const ts = Number(h?.ts);
  return h && Number.isFinite(ts) ? Math.max(0, Math.round(now - ts)) : null;
}

/** What is running now: active strategies with their mode, and whether their engine is alive. */
export function RunningNow({ compact = false }: { compact?: boolean }) {
  const list = useQuery<Strategy[]>("/strategies", { pollMs: 30_000 });
  const health = useLive((st) => st.health);
  const engines: Record<string, { label: string; age: number | null }> = {
    strategy_runner: {
      label: "strategy runner",
      age: heartbeatAge(health.strategy_runner),
    },
  };
  const active: { name: string; mode: BotMode; engine: string }[] = [];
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

/** Dashboard: the bots at a glance (today, open trades live, last results). Real trades today or
 * open: the live numbers, else the paper ones. */
export function BotCard() {
  const q = useQuery<BotStatus>("/bot?limit=30", { pollMs: 30_000 });
  const b = q.data;
  const mode = b && (b.live.today > 0 || b.open.some((t) => t.mode === "live")) ? "live" : "paper";
  const s = b ? b[mode] : null;
  const recent = (b?.trades ?? [])
    .filter(
      (t) =>
        t.closed_at &&
        t.result !== "refused" &&
        t.result !== "cancelled" &&
        !isIdeaStrategy(t.strategy ?? "") &&
        t.strategy !== "autopilot" && // removed: its trades are in the Journal
        t.strategy !== "jarvis", // the idea types and Jarvis have their own screens
    )
    .slice(0, 3);
  return (
    <Card title="Trading bots" actions={<Link to="/bot">Details →</Link>}>
      <ErrorText error={q.error} />
      {b && <RunningNow compact />}
      {b && s && (
        <>
          <p className={`bot-banner ${mode}`}>
            <ModeBadge mode={mode} /> {MODE[mode].hint}
          </p>
          <div className="bot-tiles" data-testid="bot-tiles">
            <div>
              <span className="small muted">Today</span>
              <b className={pnlCls(s.today_pnl)}>{usd(s.today_pnl)}</b>
              <Inr usd={s.today_pnl} signed />
              <span className="small muted">
                {s.today} trade{s.today === 1 ? "" : "s"}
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

function RiskForm({ b, onDone }: { b: BotStatus; onDone: () => void }) {
  const [risk, setRisk] = useState(String(b.config.risk_usd ?? ""));
  const a = useAction();
  const save = () =>
    a.run(async () => {
      await put("/bot/config", { risk_usd: risk });
      toast("ok", "Risk per paper trade saved");
      onDone();
    });
  return (
    <div className="row bot-caps">
      <label>
        Risk per paper trade ($)
        <input
          inputMode="decimal"
          value={risk}
          onChange={(e) => setRisk(e.target.value)}
          aria-label="Risk per paper trade"
        />
      </label>
      <button
        type="button"
        disabled={a.busy || !(Number(risk) > 0) || Number(risk) === Number(b.config.risk_usd)}
        onClick={() => void save()}
      >
        Save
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
      toast("ok", "Setup card settings saved");
      onDone();
    });
  const toggle = (list: string[], v: string) =>
    list.includes(v) ? list.filter((x) => x !== v) : [...list, v];
  return (
    <Card title="Setup cards: trend-following pullback">
      <p className="small muted">
        For the setup cards you get for your own orders (/entry and the posted
        ones); no bot trades them. A card comes only when the trend timeframes
        agree and price pulls back to the 7m EMA. Stop-loss and take-profit come
        from the Risk page. Saving takes effect within a minute.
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
  return (
    <>
      <ErrorText error={list.error} />
      {list.data
        ?.filter((s) => s.has_runner)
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
      <Card title="Paper risk and setup cards">
        <p className="small muted">
          Paper trades of the ideas risk this much each, never more than 1% of your
          equity. Raising it asks for your code. Bots with a runner have their own
          risk % in their settings. Results are always shown at 1,000 lots of BTC
          and 10,000 of gold, whatever was risked.
        </p>
        <RiskForm key={String(b.config.risk_usd)} b={b} onDone={onDone} />
        <button className="small" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
          {open ? "Hide" : "Show"} setup card settings
        </button>
      </Card>
      {open && <StrategySettings key={JSON.stringify(b.config.params)} b={b} onDone={onDone} />}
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
] as const;

export function BotPage() {
  const q = useQuery<BotStatus>("/bot?limit=200", { pollMs: 30_000 });
  const b = q.data;
  const [tab, setTab] = useState<(typeof BOT_TABS)[number][0]>(
    // /bot?tab=ideas opens that tab
    () => BOT_TABS.find(([t]) => t === new URLSearchParams(location.search).get("tab"))?.[0] ?? "overview",
  );
  return (
    <>
      <Tabs tabs={BOT_TABS} value={tab} onChange={setTab} />
      <div className="grid">
        {tab === "strategies" && b && (
          <StrategyLibrary b={b} onDone={q.reload} />
        )}
        {tab === "overview" && <BotJourney />}
        {tab === "overview" && <PaperQuality />}
        {tab === "overview" && <QualityBook />}
        {tab === "overview" && <OldYears />}
        {tab === "overview" && <EntryTags />}
        {tab === "overview" && <BotLeaderboard />}
        {tab === "desk" && <IdeaDesk />}
        {tab === "ideas" && (
          <>
            <BotLeaderboard initialGroup="ideas" />
            <IdeasPanel stats={b?.by_strategy} />
          </>
        )}
        {tab === "overview" && (
          <Card title="Trading bots">
            <ErrorText error={q.error} />
            <RunningNow />
            {b?.open.map((t) => (
              <OpenTrade key={t.id} t={t} />
            ))}
            <p className="small muted">
              Turn a bot on or off in the Strategies tab. In Mattermost: /bot for this status, /bot
              report for the results.
            </p>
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
