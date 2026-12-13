import { useState } from "react";
import { post, put, type Json } from "../api";
import { useAction, useQuery } from "../hooks";
import { LABELS } from "../pages/Risk";
import { Badge, Card, ErrorText, toast } from "./ui";

interface Tier {
  contracts: number;
  limits: Record<string, string | number>;
  edited: boolean;
}
interface Tiers {
  active: number | null;
  matches: boolean;
  usd_per_contract: number;
  fields: string[];
  tiers: Tier[];
}

const n0 = (v: number) => v.toLocaleString("en-US");

/** Risk page: pick the order size you trade (500 to 5,000 contracts); its limits become the
 * risk limits for every future order. Raising limits asks for your code. */
export function RiskTiers({ onApplied }: { onApplied: () => void }) {
  const q = useQuery<Tiers>("/risk-profiles");
  const [picked, setPicked] = useState<number | null>(null);
  const [edits, setEdits] = useState<Record<string, string>>({});
  const a = useAction();
  const d = q.data;
  if (!d) return <ErrorText error={q.error} />;
  const sel = picked ?? d.active ?? d.tiers[1]!.contracts;
  const tier = d.tiers.find((t) => t.contracts === sel)!;
  const value = (k: string) => edits[k] ?? String(tier.limits[k] ?? "");
  const changed = Object.keys(edits).filter(
    (k) => edits[k] !== String(tier.limits[k]),
  );
  const applied = d.active === sel && d.matches;
  const typed = (): Json =>
    Object.fromEntries(
      changed.map((k) => [
        k,
        typeof tier.limits[k] === "number" ? Number(edits[k]) : edits[k]!,
      ]),
    );
  const save = () =>
    a.run(async () => {
      q.set(await put<Tiers>(`/risk-profiles/${sel}`, { limits: typed() }));
      setEdits({});
      toast(
        "ok",
        `${n0(sel)}-contract tier saved${d.active === sel ? " and applied" : ""}`,
      );
      if (d.active === sel) onApplied();
    });
  const apply = () =>
    a.run(async () => {
      if (changed.length)
        await put(`/risk-profiles/${sel}`, { limits: typed() });
      q.set(await post<Tiers>(`/risk-profiles/${sel}/apply`, {}));
      setEdits({});
      toast(
        "ok",
        `${n0(sel)}-contract tier applied: future orders use its limits`,
      );
      onApplied();
    });
  return (
    <Card title="Order size tiers">
      <p className="small muted">
        Pick the size you trade. Its limits become the risk limits for every
        future order (open orders are not changed). Moving to a larger tier asks
        for your code; a smaller one applies at once. Dollar limits are worked
        out from the size at today's BTC price (≈ $
        {d.usd_per_contract.toFixed(2)} per contract) and are yours to edit.
      </p>
      <div
        className="tier-picker"
        role="radiogroup"
        aria-label="Order size tier"
      >
        {d.tiers.map((t) => (
          <button
            key={t.contracts}
            type="button"
            role="radio"
            aria-checked={t.contracts === sel}
            className={`${t.contracts === sel ? "on" : ""} ${t.contracts === d.active ? "applied" : ""}`}
            onClick={() => {
              setPicked(t.contracts);
              setEdits({});
            }}
          >
            {n0(t.contracts)}
            {t.contracts === d.active && <span aria-label="applied"> ✓</span>}
          </button>
        ))}
      </div>
      {d.active !== null && !d.matches && (
        <p className="warn small" data-testid="tier-drift">
          A limit was changed by hand after the {n0(d.active)}-contract tier was
          applied. Apply it again to go back to its values.
        </p>
      )}
      <p>
        <b>{n0(sel)} contracts</b> ≈ ${n0(Math.round(sel * d.usd_per_contract))}{" "}
        of BTC per order{" "}
        {applied ? (
          <Badge kind="ok">applied</Badge>
        ) : d.active === sel ? (
          <Badge kind="important">changed by hand</Badge>
        ) : null}
        {tier.edited && <span className="muted small"> · edited</span>}
      </p>
      <div className="tier-fields">
        {d.fields.map((k) => (
          <label key={k}>
            {LABELS[k] ?? k}
            <input
              aria-label={LABELS[k] ?? k}
              value={value(k)}
              onChange={(e) => setEdits({ ...edits, [k]: e.target.value })}
            />
          </label>
        ))}
      </div>
      <div className="row">
        <button
          type="button"
          className="primary"
          disabled={a.busy || (applied && !changed.length)}
          onClick={() => void apply()}
        >
          {applied && !changed.length
            ? `${n0(sel)} contracts applied`
            : `Apply ${n0(sel)} contracts`}
        </button>
        <button
          type="button"
          disabled={a.busy || !changed.length}
          onClick={() => void save()}
        >
          Save values
        </button>
      </div>
      <ErrorText error={a.error} />
    </Card>
  );
}
