import { BracketPresets } from "../components/BracketPresets";
import { RiskTiers } from "../components/RiskTiers";
import { useState } from "react";
import { put, qs, type Json } from "../api";
import { Card, ErrorText, toast } from "../components/ui";
import { useAction, useQuery } from "../hooks";

export const LABELS: Record<string, string> = {
  max_order_size: "Max order size (contracts)",
  auto_protect_positions: "Add a stop-loss / take-profit to unprotected positions",
  leave_external_positions: "Leave positions I open on Delta itself alone",
  trailing_stop: "Trailing stop on (bots)",
  trail_atr: "Trailing distance (x ATR)",
  trail_after_r: "Start trailing after (R in profit)",
  trail_minutes: "ATR candles for trailing (minutes)",
  order_trail_be_r: "Your orders: break-even at (R)",
  order_trail_after_r: "Your orders: trail from (R)",
  order_trail_atr: "Your orders: distance (x ATR)",
  order_trail_minutes: "Your orders: ATR candles (minutes)",
  my_trail_all: "Trail stop on every order of yours",
  my_partial_all: "Part profit on every order of yours",
  order_partial_r: "Part profit at (R in profit)",
  order_partial_pct: "Part profit: close (% of the position)",
  bad_hours: "Your losing hours (IST, e.g. 22-1, 14)",
  bad_hours_mode: "In those hours",
  min_stop_pct: "Closest stop-loss allowed (% of price)",
  max_position_risk_pct: "Most one position may lose at its stop (% of account)",
  position_risk_mode: "When a position is past that",
  min_rr: "Minimum reward : risk, from the price now",
  daily_loss_at_stops: "Count open stops in the daily loss limit",
  edge_guard: "When a strategy's edge fades",
  edge_guard_skip: "Leave these strategies alone (comma list)",
  news_blackout_min: "News blackout (minutes)",
  breaker_losses: "Circuit breaker: losses in a row",
  breaker_daily_r: "Circuit breaker: R lost in a day",
  default_order_size: "Default order size for live orders (contracts, 0 = Mattermost orders off)",
  max_order_notional: "Max order notional (USD)",
  max_position_notional: "Max position notional per symbol (USD)",
  max_total_exposure: "Max total exposure (USD)",
  max_leverage: "Max leverage",
  max_daily_loss: "Max daily loss ($)",
  pnl_asset: "PnL asset",
  max_open_orders: "Max open orders",
  min_liq_distance_pct: "Min distance to liquidation (%)",
  price_band_pct: "Price band around mark (%)",
  max_mark_age_s: "Max mark price age (s)",
  max_orders_per_minute: "Max orders per minute",
  equity_notional_multiple: "Size limits from equity: M (× equity, 0 = off)",
  daily_loss_pct: "Max daily loss (% of equity, 0 = use the $ amount)",
  correlation_groups: "Correlated groups (JSON)",
  require_stop_loss: "Every new order needs a stop-loss (bracket)",
};

/** Only the fields that changed, typed like the original values. */
export function diffLimits(
  orig: Json,
  form: Record<string, string>,
): { changes: Json; errors: string[] } {
  const changes: Json = {};
  const errors: string[] = [];
  for (const [k, v] of Object.entries(form)) {
    const o = orig[k];
    if (typeof o === "object" && o !== null) {
      try {
        const parsed: unknown = JSON.parse(v);
        if (JSON.stringify(parsed) !== JSON.stringify(o)) changes[k] = parsed;
      } catch {
        errors.push(`${k}: not valid JSON`);
      }
    } else if (typeof o === "number") {
      const n = Number(v);
      if (v.trim() === "" || !Number.isFinite(n))
        errors.push(`${k}: not a number`);
      else if (n !== o) changes[k] = n;
    } else if (String(o ?? "") !== v) {
      changes[k] = v;
    }
  }
  return { changes, errors };
}

/** Starting points the owner can load into the form, review and save (loosening still asks
 * for a code). Values are what the form expects: strings, JSON for groups. */
export const PRESETS: {
  name: string;
  note: string;
  values: Record<string, string>;
}[] = [
  {
    name: "100x, 500-contract lots",
    note:
      "For orders of 500-2,000 BTCUSD contracts (about 24k-96k USD notional) at up to 100x. " +
      "At 100x liquidation is only about 0.5% from entry, so the liquidation-distance minimum " +
      "drops to 0.25% (below that the Alert agent warns, and Risk refuses adding to the " +
      "position). Daily loss and the other checks are left as they are.",
    values: {
      max_leverage: "100",
      max_order_size: "2000",
      max_order_notional: "100000",
      max_position_notional: "120000",
      max_total_exposure: "150000",
      min_liq_distance_pct: "0.25",
      correlation_groups: JSON.stringify(
        {
          crypto_majors: {
            symbols: ["BTCUSD", "ETHUSD"],
            max_notional: 150000,
          },
        },
        null,
        2,
      ),
    },
  },
];

const SLTP_KEYS = ["reward_risk", "default_stop_pct", "auto_bracket_alerts"];

/** Plain-words help under each setting. */
export const HELP: Record<string, string> = {
  default_order_size:
    "LIVE orders only (real money). The size the Mattermost “Place order” button sends and the app's order ticket starts at. 0 = Place order in Mattermost is off (safe: nothing can be placed from there by accident). To place real orders from Mattermost setup cards, set a small size here, e.g. 10–50. Paper trading and the bot never use it. 1000 contracts = 1 BTC.",
  max_order_size: "The biggest single order allowed, in contracts. Bigger orders are refused.",
  max_daily_loss: "If today's loss (UTC day) reaches this many dollars, new orders that add risk are refused until tomorrow.",
  daily_loss_pct: "The same, as a % of your equity at the start of the day. When set (not 0) it replaces the dollar amount above.",
  require_stop_loss: "Orders that open or add to a position must carry a stop-loss.",
  leave_external_positions: "On: a position you open on Delta's own site or app gets no stop-loss / take-profit from this app and no trailing or part profit from the switches below (a box you tick on that position still counts; the kill switch still closes it). Positions opened from this app stay protected. Off: every position is protected, whoever opened it.",
  auto_protect_positions: "Any position found without a stop-loss / take-profit (even one opened on Delta's site) gets them added.",
  trailing_stop:
    "Once a trade is in profit, its stop follows the price up (long) or down (short), never back. Bot and strategy trades (paper and live bot trades). Your own orders trail only when you tick 'Trail stop'.",
  trail_atr: "How far behind the best price the stop follows, in ATRs (the average candle size). 10 is wide: it rides long trends.",
  trail_after_r: "Start trailing once the trade has made this many R (1 = as much as it risked).",
  trail_minutes: "Candle size used to measure the ATR for trailing (30 = 30-minute candles).",
  order_trail_be_r: "Orders with 'Trail stop' ticked: move the stop to entry plus fees once the trade is this many R up (0 = never).",
  order_trail_after_r: "Orders with 'Trail stop' ticked: from this many R up, the stop follows the best price.",
  order_trail_atr: "How far behind the best price your trailing stop follows, in ATRs; never closer than half the original risk, never past the price.",
  order_trail_minutes: "Candle size for the ATR of your trailing stop (15 = 15-minute candles).",
  my_trail_all: "On: every order of yours starts with 'Trail stop' ticked (untick it on an order to leave that one out). Off: only orders you tick.",
  my_partial_all: "On: every order of yours starts with 'Part profit' ticked (untick it on an order to leave that one out).",
  order_partial_r: "Once the price is this many R in profit (1 = as much as the trade risked), part of the position closes at market. Once per position.",
  order_partial_pct: "How much of the position that closes (10-90%). The stop-loss and take-profit keep covering the rest.",
  bad_hours: "Hours (India time) when your own trades lose, from the Report card. Ranges wrap past midnight (22-1 = 22, 23, 0, 1).",
  min_stop_pct: "A new order whose stop-loss is closer than this % of the price is refused: the spread and ordinary noise would take it out (0.05% = $50 on BTC at 100k). 0 = off.",
  max_position_risk_pct: "Counts the whole position on a symbol: what is already open, what is resting and what you add. 1 = at most 1% of your account lost when the stop is hit. A position without a stop counts the default stop distance.",
  position_risk_mode: "Off: nothing. Warn: an alert when an open position is past the cap, also one opened by hand on Delta, with the size that would fit. Block: orders that would take a position past the cap are refused too (closing is always allowed; orders placed on Delta's own site cannot be refused, only warned about).",
  min_rr: "With a stop-loss and a take-profit, the target must pay at least this many times the risk, measured from where the order fills now (a market order: the current price). Stops chasing a move that already happened. 0 = off (the ticket still shows it).",
  daily_loss_at_stops: "On: today's loss plus what every open position would lose at its stop plus this order's loss at its stop must stay under the daily loss limit, so you cannot stack trades that together could break it.",
  bad_hours_mode: "Off: nothing. Warn: the order ticket asks you to confirm each order in those hours. Block: Risk refuses your orders that add risk in those hours (closing is always allowed).",
  edge_guard: "Each night every bot / strategy's last 20 trades are compared with its own record. Alert: you get a message when they do clearly worse. Pause: the strategy is paused too (you start it again).",
  edge_guard_skip: "Strategy names the edge guard leaves alone.",
  news_blackout_min: "Bot and strategies open nothing this many minutes before and after big US news (CPI, FOMC, NFP). 0 = off.",
  breaker_losses: "A live strategy that loses this many trades in a row today stops opening trades until tomorrow. 0 = off.",
  breaker_daily_r: "…or once it has lost this many R in total today. Paper is never paused (it collects data).",
  equity_notional_multiple:
    "M: the biggest order may be M × your equity in dollar value (position 1.2 M ×, all positions 1.5 M ×). 0 = use the fixed dollar limits instead.",
  max_leverage: "The most leverage allowed. At 100x a 1% move against you is about your whole margin.",
  max_order_notional: "Biggest order in dollar value (contracts × price × 0.001 for BTC).",
  max_position_notional: "Biggest position per symbol in dollar value, open orders included.",
  max_total_exposure: "All positions together, in dollar value.",
  min_liq_distance_pct: "Refuse adding to a position whose liquidation price would be closer than this % to the price.",
  price_band_pct: "Refuse limit / stop prices further than this % from the market (catches typos).",
  max_mark_age_s: "Refuse orders when the latest price is older than this (a stale feed).",
  max_orders_per_minute: "A brake on runaway order loops.",
  max_open_orders: "Most orders open at once.",
  pnl_asset: "Currency the daily loss is measured in.",
  correlation_groups: "Symbols that move together share one dollar budget (BTC and ETH).",
};

/** Settings picked from a list. */
export const CHOICES: Record<string, string[]> = {
  bad_hours_mode: ["off", "warn", "block"],
  edge_guard: ["off", "alert", "pause"],
  position_risk_mode: ["off", "warn", "block"],
};
const TEXT_KEYS = ["pnl_asset", "bad_hours", "edge_guard_skip"];

export const SECTIONS: {
  id: string;
  title: string;
  note: string;
  keys: string[];
  hideWhenEquity?: boolean;
}[] = [
  { id: "size", title: "Order size", note: "How many contracts an order uses and may use.", keys: ["default_order_size", "max_order_size", "max_position_risk_pct", "position_risk_mode"] },
  { id: "loss", title: "Daily loss limit", note: "Stops new risk after a bad day.", keys: ["max_daily_loss", "daily_loss_pct"] },
  { id: "protect", title: "Protection on every trade", note: "Stops on every position, whoever opened it.", keys: ["require_stop_loss", "auto_protect_positions", "leave_external_positions"] },
  { id: "trail", title: "Trailing stop", note: "Locks in profit as a trade moves your way.", keys: ["trailing_stop", "trail_atr", "trail_after_r", "trail_minutes", "order_trail_be_r", "order_trail_after_r", "order_trail_atr", "order_trail_minutes", "my_trail_all"] },
  { id: "partial", title: "Part profit", note: "Bank part of a winner early; the stop and target keep the rest.", keys: ["my_partial_all", "order_partial_r", "order_partial_pct"] },
  { id: "stops", title: "Stop and target checks", note: "Every new order that adds risk (yours and the bots').", keys: ["min_stop_pct", "min_rr", "daily_loss_at_stops"] },
  { id: "hours", title: "Your losing hours", note: "Stop yourself trading when you usually lose (see the Report card).", keys: ["bad_hours", "bad_hours_mode"] },
  { id: "auto", title: "Bot and strategies", note: "Extra brakes for automated trading (paper only uses the news blackout).", keys: ["news_blackout_min", "breaker_losses", "breaker_daily_r", "edge_guard", "edge_guard_skip"] },
  {
    id: "exposure",
    title: "How big positions may get",
    note: "Leverage and dollar-value caps.",
    keys: ["equity_notional_multiple", "max_leverage", "max_order_notional", "max_position_notional", "max_total_exposure"],
    hideWhenEquity: true,
  },
];
const SECTIONED = new Set(SECTIONS.flatMap((x) => x.keys));
const FIXED_DOLLAR = ["max_order_notional", "max_position_notional", "max_total_exposure"];

/** Equity-based size limits on: the fixed dollar ones are not used, so they are hidden. */
export function equityOn(form: Record<string, string>): boolean {
  return Number(form.equity_notional_multiple ?? 0) > 0;
}

/** What the words on this page (and the Bot / Strategies pages) mean. */
export function Glossary() {
  return (
    <details className="card glossary">
      <summary>
        <b>What the words mean</b> (R, contracts, notional, ATR…)
      </summary>
      <dl className="small">
        <dt>R</dt>
        <dd>
          What one trade risks: the distance from entry to the stop-loss, in money. +2R = won twice what was risked; −1R = lost the planned
          amount. Results in R compare fairly whatever the size.
        </dd>
        <dt>Contracts</dt>
        <dd>The order size on Delta. 1 BTCUSD contract = 0.001 BTC; 1000 contracts = 1 BTC, so a $1 move = $1 profit or loss.</dd>
        <dt>Notional</dt>
        <dd>The dollar value of a position: contracts × 0.001 × the BTC price (1000 contracts at $90,000 = $90,000).</dd>
        <dt>Equity</dt>
        <dd>Your account's value now, open profit and loss included.</dd>
        <dt>M (× equity)</dt>
        <dd>A multiplier: with M = 100 and $3,500 equity, the biggest order is about $350,000 notional.</dd>
        <dt>Leverage</dt>
        <dd>Notional ÷ margin. 100x: a 1% move is about your whole margin for that position.</dd>
        <dt>ATR</dt>
        <dd>Average True Range: the average size of a candle. Stops and trails use it so they fit how much the market is moving.</dd>
        <dt>Mark price</dt>
        <dd>Delta's fair price, used for stops and liquidation (not the last trade, which can spike).</dd>
        <dt>Paper / Live</dt>
        <dd>Paper is simulated, no money; live sends real orders on Delta.</dd>
      </dl>
    </details>
  );
}

/** "Risk : Reward" as two boxes (1 : 2, 2 : 10 ...) stored as one number, reward per 1 risk. */
export function parseRatio(risk: string, reward: string): string | null {
  const a = Number(risk);
  const b = Number(reward);
  if (!(a > 0) || !(b > 0)) return null;
  return String(Math.round((b / a) * 10000) / 10000);
}

function RiskReward({
  value,
  onChange,
}: {
  value: string;
  onChange: (v: string) => void;
}) {
  const [parts, setParts] = useState<{ risk: string; reward: string } | null>(
    null,
  );
  const shown = parts ?? { risk: "1", reward: value };
  const set = (p: { risk: string; reward: string }) => {
    setParts(p);
    const r = parseRatio(p.risk, p.reward);
    if (r !== null) onChange(r);
  };
  return (
    <label className="inline rr-boxes">
      Risk : Reward
      <input
        aria-label="Risk part"
        inputMode="decimal"
        value={shown.risk}
        onChange={(e) => set({ ...shown, risk: e.target.value })}
      />
      <span>:</span>
      <input
        aria-label="Reward part"
        inputMode="decimal"
        value={shown.reward}
        onChange={(e) => set({ ...shown, reward: e.target.value })}
      />
      <span className="muted small">= 1 : {value}</span>
    </label>
  );
}

export function sltpExample(
  stopPct: string | undefined,
  rr: string | undefined,
): string {
  const s = Number(stopPct);
  const r = Number(rr);
  if (!(s > 0) || !(r > 0)) return "";
  const tp = s * r;
  const liq = (lev: number) => 100 / lev - 0.5;
  const warn =
    s >= liq(100)
      ? ` At 100x liquidation is about ${liq(100).toFixed(2)}% away: this stop is too wide for 100x.`
      : "";
  return `Long at 50,000: stop-loss ${(50000 * (1 - s / 100)).toLocaleString("en-US")} (−${s}%), take-profit ${(50000 * (1 + tp / 100)).toLocaleString("en-US")} (+${+tp.toFixed(4)}%).${warn}`;
}

const show = (v: unknown) =>
  typeof v === "object" && v !== null
    ? JSON.stringify(v, null, 2)
    : String(v ?? "");

export function Risk() {
  const [scope, setScope] = useState("*");
  const q = useQuery<Json>(
    `/risk-limits${qs({ symbol: scope === "*" ? undefined : scope })}`,
  );
  const [edits, setEdits] = useState<Record<string, string>>({});
  const a = useAction();
  const form: Record<string, string> = Object.fromEntries(
    Object.entries(q.data ?? {}).map(([k, v]) => [k, edits[k] ?? show(v)]),
  );
  const setForm = (f: Record<string, string>) => setEdits(f);
  const { changes, errors } = q.data
    ? diffLimits(q.data, form)
    : { changes: {}, errors: [] };
  const save = () =>
    a.run(async () => {
      // Show the limits the server saved at once, so the form never flashes the old values.
      q.set(await put<Json>(`/risk-limits${qs({ symbol: scope })}`, changes));
      setEdits({});
      toast("ok", `Risk limits saved (${Object.keys(changes).join(", ")})`);
    });
  const field = (k: string) => (
    <label key={k}>
      {LABELS[k] ?? k}
      {typeof q.data?.[k] === "boolean" ? (
        <input
          type="checkbox"
          name={k}
          checked={form[k] === "true"}
          onChange={(e) => setForm({ ...form, [k]: String(e.target.checked) })}
        />
      ) : CHOICES[k] ? (
        <select
          name={k}
          value={form[k]}
          onChange={(e) => setForm({ ...form, [k]: e.target.value })}
        >
          {CHOICES[k].map((o) => (
            <option key={o} value={o}>
              {o}
            </option>
          ))}
        </select>
      ) : k === "correlation_groups" ? (
        <textarea
          name={k}
          rows={6}
          value={form[k]}
          onChange={(e) => setForm({ ...form, [k]: e.target.value })}
        />
      ) : (
        <input
          name={k}
          inputMode={TEXT_KEYS.includes(k) ? undefined : "decimal"}
          value={form[k]}
          onChange={(e) => setForm({ ...form, [k]: e.target.value })}
        />
      )}
      {HELP[k] && <span className="muted small field-help">{HELP[k]}</span>}
    </label>
  );
  return (
    <>
    <Glossary />
    <RiskTiers onApplied={() => {
      setEdits({});
      q.reload();
    }} />
    <Card title="Risk limits">
      <p className="muted">
        Tightening a limit applies immediately. Raising (loosening) one asks you
        to confirm it's you. Every change is in the audit log.
      </p>
      <label className="inline">
        Scope
        <input
          aria-label="Scope"
          value={scope}
          onChange={(e) => {
            setScope(e.target.value.toUpperCase() || "*");
            setEdits({});
          }}
          placeholder="* = global, or a symbol"
        />
      </label>
      {scope === "*" && (
        <div className="presets">
          <span className="muted small">Presets (review, then save):</span>
          {PRESETS.map((p) => (
            <button
              type="button"
              key={p.name}
              title={p.note}
              onClick={() => {
                setEdits({ ...edits, ...p.values });
                toast(
                  "info",
                  `Loaded "${p.name}": check the values, then save. ${p.note}`,
                );
              }}
            >
              {p.name}
            </button>
          ))}
        </div>
      )}
      <ErrorText error={q.error} />
      <form
        className="limits"
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
      >
        {"reward_risk" in form && (
          <fieldset className="sltp" data-testid="sltp">
            <legend>Stop-loss and take-profit</legend>
            <RiskReward
              value={form.reward_risk ?? "2"}
              onChange={(v) => setForm({ ...form, reward_risk: v })}
            />
            <label className="inline">
              Default stop-loss distance
              <input
                name="default_stop_pct"
                aria-label="Default stop-loss distance (%)"
                inputMode="decimal"
                value={form.default_stop_pct ?? ""}
                onChange={(e) =>
                  setForm({ ...form, default_stop_pct: e.target.value })
                }
              />
              % from the entry
            </label>
            <label className="check">
              <input
                type="checkbox"
                name="auto_bracket_alerts"
                checked={form.auto_bracket_alerts === "true"}
                onChange={(e) =>
                  setForm({
                    ...form,
                    auto_bracket_alerts: String(e.target.checked),
                  })
                }
              />{" "}
              Add this stop-loss and take-profit to TradingView entries that
              arrive without them
            </label>
            <p className="muted small" data-testid="sltp-example">
              {sltpExample(form.default_stop_pct, form.reward_risk)}
            </p>
          </fieldset>
        )}
        {SECTIONS.map((sec) => {
          const hide = sec.hideWhenEquity && equityOn(form);
          const keys = sec.keys.filter(
            (k) => k in form && !(hide && FIXED_DOLLAR.includes(k)),
          );
          if (!keys.length) return null;
          return (
            <fieldset key={sec.title} data-testid={`risk-${sec.id}`}>
              <legend>{sec.title}</legend>
              <p className="muted small">{sec.note}</p>
              {keys.map((k) => field(k))}
              {hide && (
                <p className="muted small">
                  Fixed dollar limits (order / position / total) are hidden: they
                  are not used while “Size limits from equity” is on.
                </p>
              )}
            </fieldset>
          );
        })}
        <details className="advanced-limits">
          <summary>Advanced (rarely changed)</summary>
          {Object.keys(form)
            .filter((k) => !SLTP_KEYS.includes(k) && !SECTIONED.has(k))
            .map((k) => field(k))}
        </details>
        {errors.map((x) => (
          <p key={x} className="error">
            {x}
          </p>
        ))}
        <div className="row">
          <button
            type="submit"
            className="primary"
            disabled={
              a.busy || errors.length > 0 || Object.keys(changes).length === 0
            }
          >
            Save {Object.keys(changes).length || ""} change
            {Object.keys(changes).length === 1 ? "" : "s"}
          </button>
          <button
            type="button"
            onClick={() => {
              setEdits({});
              q.reload();
            }}
          >
            Reset
          </button>
        </div>
        <ErrorText error={a.error} />
      </form>
    </Card>
    <BracketPresets />
    </>
  );
}
