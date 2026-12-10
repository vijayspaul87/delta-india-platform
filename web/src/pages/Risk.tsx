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
};

/** Only the fields that changed, typed like the original values. */
export function diffLimits(orig: Json, form: Record<string, string>): { changes: Json; errors: string[] } {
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
      if (v.trim() === "" || !Number.isFinite(n)) errors.push(`${k}: not a number`);
      else if (n !== o) changes[k] = n;
    } else if (String(o ?? "") !== v) {
      changes[k] = v;
    }
  }
  return { changes, errors };
}

const show = (v: unknown) => (typeof v === "object" && v !== null ? JSON.stringify(v, null, 2) : String(v ?? ""));

export function Risk() {
  const [scope, setScope] = useState("*");
  const q = useQuery<Json>(`/risk-limits${qs({ symbol: scope === "*" ? undefined : scope })}`);
  const [edits, setEdits] = useState<Record<string, string>>({});
  const a = useAction();
  const form: Record<string, string> = Object.fromEntries(
    Object.entries(q.data ?? {}).map(([k, v]) => [k, edits[k] ?? show(v)]),
  );
  const setForm = (f: Record<string, string>) => setEdits(f);
  const { changes, errors } = q.data ? diffLimits(q.data, form) : { changes: {}, errors: [] };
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
        Tightening a limit applies immediately. Raising (loosening) one asks you to confirm it's you. Every change is in the
        audit log.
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
            {k === "correlation_groups" ? (
              <textarea name={k} rows={6} value={form[k]} onChange={(e) => setForm({ ...form, [k]: e.target.value })} />
            ) : (
              <input name={k} value={form[k]} onChange={(e) => setForm({ ...form, [k]: e.target.value })} />
            )}
          </label>
        ))}
        {errors.map((x) => (
          <p key={x} className="error">
            {x}
          </p>
        ))}
        <div className="row">
          <button type="submit" className="primary" disabled={a.busy || errors.length > 0 || Object.keys(changes).length === 0}>
            Save {Object.keys(changes).length || ""} change{Object.keys(changes).length === 1 ? "" : "s"}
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
