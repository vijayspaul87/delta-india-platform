import { useState } from "react";
import { put, qs, type Json } from "../api";
import { Card, ErrorText, toast } from "../components/ui";
import { useAction, useQuery } from "../hooks";

const LABELS: Record<string, string> = {
  max_order_size: "Max order size (contracts)",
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
        {Object.keys(form).map((k) => (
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
  );
}
