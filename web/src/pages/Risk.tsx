import { BracketPresets } from "../components/BracketPresets";
import { RiskTiers } from "../components/RiskTiers";
import { useState } from "react";
import { put, qs, type Json } from "../api";
import { Card, ErrorText, toast } from "../components/ui";
import { useAction, useQuery } from "../hooks";

export const LABELS: Record<string, string> = {
  max_order_size: "Max order size (contracts)",
  auto_protect_positions: "Add a stop-loss / take-profit to any position without one (also positions opened on Delta)",
  trailing_stop:
    "Trailing stop (global): manual, bot and strategy trades, paper and live; once in profit the stop follows the price (off needs your code)",
  trail_atr: "Trailing distance (x ATR)",
  trail_after_r: "Start trailing after (R in profit)",
  trail_minutes: "ATR candles for trailing (minutes)",
  news_blackout_min:
    "News blackout: no new bot / strategy entries this many minutes before and after CPI, FOMC, NFP… (0 = off)",
  breaker_losses: "Circuit breaker: pause a strategy for the day after this many losses in a row (0 = off)",
  breaker_daily_r: "Circuit breaker: pause a strategy for the day after losing this many R today (0 = off)",
  default_order_size: "Default order size (contracts; ticket start, Mattermost orders; 0 = off)",
  max_order_notional: "Max order notional (USD)",
  max_position_notional: "Max position notional per symbol (USD)",
  max_total_exposure: "Max total exposure (USD)",
  max_leverage: "Max leverage",
  max_daily_loss: "Max daily loss (PnL asset)",
  pnl_asset: "PnL asset",
  max_open_orders: "Max open orders",
  min_liq_distance_pct: "Min distance to liquidation (%)",
  price_band_pct: "Price band around mark (%)",
  max_mark_age_s: "Max mark price age (s)",
  max_orders_per_minute: "Max orders per minute",
  equity_notional_multiple:
    "Dollar limits as × equity (0 = off; order M×, position 1.2M×, exposure and groups 1.5M× your live equity)",
  daily_loss_pct: "Max daily loss as % of equity (0 = off: the fixed amount above)",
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
  return (
    <>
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
        {Object.keys(form)
          .filter((k) => !SLTP_KEYS.includes(k))
          .map((k) => (
            <label key={k}>
              {LABELS[k] ?? k}
              {typeof q.data?.[k] === "boolean" ? (
                <input
                  type="checkbox"
                  name={k}
                  checked={form[k] === "true"}
                  onChange={(e) =>
                    setForm({ ...form, [k]: String(e.target.checked) })
                  }
                />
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
                  value={form[k]}
                  onChange={(e) => setForm({ ...form, [k]: e.target.value })}
                />
              )}
            </label>
          ))}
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
