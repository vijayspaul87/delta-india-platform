// Order-ticket helpers that work from the leverage: size by margin or % of available margin,
// live cost / liquidation summary, and TP / SL set by return on margin (ROE).
import { useEffect, useState } from "react";
import type { Product } from "../api";
import {
  contractsForMargin,
  contractsForRisk,
  rewardRisk,
  roundDownToStep,
  liquidationPrice,
  marginFor,
  notional,
  outcomeAt,
  priceForRoe,
  roundToTick,
} from "../calc";
import { fmt, num, price } from "../format";

export type SizeMode = "contracts" | "margin" | "risk";

const PCTS = [10, 25, 50, 75, 100];

export interface CalcInputs {
  product?: Product;
  leverage: number | null;
  entry: number | null; // limit / trigger price, else the mark
  available: number | null;
  long: boolean;
  postOnly: boolean;
  stop?: number | null; // bracket stop-loss price, if set
}

export function feeRate(p: Product | undefined, postOnly: boolean): number {
  return (
    num(postOnly ? p?.maker_commission_rate : p?.taker_commission_rate) ?? 0
  );
}

/** Size input: contracts, USD margin at the current leverage, or USD risked to the stop;
 * always rounded down to the lot (e.g. multiples of 500). */
export function Sizing({
  c,
  size,
  onSize,
  lot,
  onLot,
}: {
  c: CalcInputs;
  size: string;
  onSize: (contracts: string) => void;
  lot: number;
  onLot: (lot: number) => void;
}) {
  const [mode, setMode] = useState<SizeMode>("contracts");
  const [amount, setAmount] = useState("");
  const lev = c.leverage ?? 0;
  const fee = feeRate(c.product, c.postOnly);
  const step = lot > 0 ? lot : 1;
  const fromAmount = (m: number, md: SizeMode) => {
    if (!(m > 0) || !c.entry) return 0;
    if (md === "risk")
      return c.stop ? contractsForRisk(m, c.entry, c.stop, c.product, step) : 0;
    return lev
      ? roundDownToStep(
          contractsForMargin(m, lev, c.entry, c.product, fee),
          step,
        )
      : 0;
  };
  const setFromAmount = (v: string, md: SizeMode = mode) => {
    setAmount(v);
    const n0 = fromAmount(Number(v), md);
    onSize(Number(v) > 0 ? String(n0) : "");
  };
  // risk sizing follows the stop and the entry as they change
  useEffect(() => {
    if (mode !== "risk" || !(Number(amount) > 0)) return;
    const next = String(fromAmount(Number(amount), "risk"));
    if (next !== size) onSize(next);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mode, amount, c.stop, c.entry, step]);
  const n = Number(size) || 0;
  const unit = c.product?.contract_unit_currency ?? "";
  const cv = num(c.product?.contract_value ?? null);
  const offLot = step > 1 && n > 0 && n % step !== 0;
  const bump = (d: number) =>
    onSize(String(Math.max(0, roundDownToStep(n, step) + d * step)));
  return (
    <div className="sizing">
      <div className="sizing-head">
        <span>Size</span>
        <div className="seg small seg3" role="radiogroup" aria-label="Size in">
          {(
            [
              ["contracts", "Contracts"],
              ["margin", "Margin $"],
              ["risk", "Risk $"],
            ] as const
          ).map(([m, label]) => (
            <button
              type="button"
              key={m}
              role="radio"
              aria-checked={mode === m}
              className={mode === m ? "on" : ""}
              onClick={() => {
                setMode(m);
                if (m !== "contracts" && amount) setFromAmount(amount, m);
              }}
            >
              {label}
            </button>
          ))}
        </div>
      </div>
      {mode === "contracts" ? (
        <span className="with-btn">
          <button
            type="button"
            aria-label="One lot less"
            onClick={() => bump(-1)}
          >
            −
          </button>
          <input
            name="size"
            aria-label="Size (contracts)"
            inputMode="numeric"
            value={size}
            onChange={(e) => onSize(e.target.value)}
          />
          <button
            type="button"
            aria-label="One lot more"
            onClick={() => bump(1)}
          >
            +
          </button>
        </span>
      ) : (
        <input
          name={mode === "risk" ? "risk_usd" : "margin"}
          aria-label={mode === "risk" ? "Risk (USD)" : "Margin (USD)"}
          inputMode="decimal"
          placeholder={
            mode === "risk"
              ? "USD you accept to lose at the stop"
              : "USD of margin to use"
          }
          value={amount}
          onChange={(e) => setFromAmount(e.target.value)}
        />
      )}
      {mode !== "risk" && (
        <div
          className="pct-row"
          role="group"
          aria-label="Use a share of available margin"
        >
          {PCTS.map((p) => (
            <button
              type="button"
              key={p}
              disabled={!c.available || !c.entry || !lev}
              onClick={() => {
                setMode("margin");
                setFromAmount(((c.available ?? 0) * p) / 100 + "", "margin");
              }}
            >
              {p}%
            </button>
          ))}
        </div>
      )}
      <div className="lot-row small">
        <label className="inline">
          Lot
          <input
            name="lot"
            aria-label="Lot size (contracts)"
            inputMode="numeric"
            value={String(step)}
            onChange={(e) =>
              onLot(Math.max(1, Math.floor(Number(e.target.value) || 1)))
            }
          />
        </label>
        <span className="muted">
          {step > 1
            ? `sizes round down to multiples of ${step}`
            : "any whole number of contracts"}
        </span>
      </div>
      <p
        className={`small sizing-note ${offLot ? "warn" : "muted"}`}
        data-testid="size-note"
      >
        {mode === "risk" && !c.stop
          ? "Set a stop-loss below (Bracket) to size from risk."
          : offLot
            ? `${fmt(n, 0)} is not a multiple of your lot (${step}).`
            : `= ${fmt(n, 0)} contracts${step > 1 ? ` (${fmt(n / step, 2)} lots)` : ""}${
                cv ? ` · ${fmt(n * cv, 4)} ${unit}` : ""
              } at ${lev || "?"}x`}
      </p>
    </div>
  );
}

/** What the order costs and where it would be liquidated, recomputed as you type. */
export function CostSummary({ c, size }: { c: CalcInputs; size: number }) {
  const lev = c.leverage ?? 0;
  const e = c.entry;
  const mm = num(c.product?.maintenance_margin_pct ?? null);
  const tick = c.product?.tick_size;
  const not = e ? notional(size, e, c.product) : null;
  const mar = e ? marginFor(size, lev, e, c.product) : null;
  const fee = not !== null ? not * feeRate(c.product, c.postOnly) : null;
  const liq = e && mm !== null ? liquidationPrice(e, lev, mm, c.long) : null;
  const dist = e && liq ? (Math.abs(e - liq) / e) * 100 : null;
  const short =
    c.available !== null &&
    mar !== null &&
    fee !== null &&
    mar + fee > c.available;
  return (
    <dl className="calc" data-testid="cost-summary">
      <dt>Leverage</dt>
      <dd>{lev ? `${fmt(lev, 0)}x` : "—"}</dd>
      <dt>Notional</dt>
      <dd>{not !== null ? `${fmt(not)} USD` : "—"}</dd>
      <dt>Margin required</dt>
      <dd className={short ? "neg" : ""} data-testid="margin-req">
        {mar !== null ? `${fmt(mar)} USD` : "—"}
      </dd>
      <dt>Available margin</dt>
      <dd>{c.available !== null ? `${fmt(c.available)} USD` : "—"}</dd>
      <dt>Est. fee</dt>
      <dd>{fee !== null ? `${fmt(fee, 4)} USD` : "—"}</dd>
      <dt>Liq. price ≈</dt>
      <dd data-testid="liq-est">
        {liq !== null ? price(liq, tick) : "—"}
        {dist !== null && (
          <span className="muted small"> ({fmt(dist, 2)}% away)</span>
        )}
      </dd>
      {short && (
        <dd className="neg full" role="alert">
          Not enough available margin for this size at {fmt(lev, 0)}x.
        </dd>
      )}
    </dl>
  );
}

/** One bracket leg: a price, or a return on margin that sets the price. */
export function BracketLeg({
  kind,
  c,
  size,
  value,
  onPrice,
}: {
  kind: "tp" | "sl";
  c: CalcInputs;
  size: number;
  value: string;
  onPrice: (p: string) => void;
}) {
  const [roe, setRoe] = useState("");
  const lev = c.leverage ?? 0;
  const e = c.entry;
  const sign = kind === "tp" ? 1 : -1;
  const px = num(value);
  const out =
    e && px && lev ? outcomeAt(e, px, size, lev, c.long, c.product) : null;
  const shownRoe =
    roe !== ""
      ? roe
      : out
        ? fmt(Math.abs(out.roePct), 1).replace(/,/g, "")
        : "";
  const mm = num(c.product?.maintenance_margin_pct ?? null);
  const liq =
    e && mm !== null && lev ? liquidationPrice(e, lev, mm, c.long) : null;
  const pastLiq =
    kind === "sl" && px && liq ? (c.long ? px <= liq : px >= liq) : false;
  return (
    <div className="leg">
      <label className="inline">
        {kind === "tp" ? "Take-profit" : "Stop-loss"}
        <input
          name={kind}
          inputMode="decimal"
          value={value}
          onChange={(ev) => {
            setRoe("");
            onPrice(ev.target.value);
          }}
        />
      </label>
      <label className="inline roe">
        {kind === "tp" ? "+" : "−"}ROE %
        <input
          name={`${kind}_roe`}
          inputMode="decimal"
          value={shownRoe}
          onChange={(ev) => {
            const v = ev.target.value;
            setRoe(v);
            const r = Number(v);
            if (e && lev && r > 0)
              onPrice(
                roundToTick(
                  priceForRoe(e, lev, sign * r, c.long),
                  c.product?.tick_size,
                ),
              );
            else if (v === "") onPrice("");
          }}
        />
      </label>
      <span
        className={`small leg-out ${out ? (out.pnl >= 0 ? "pos" : "neg") : "muted"}`}
        data-testid={`${kind}-outcome`}
      >
        {out
          ? `${out.pnl >= 0 ? "+" : ""}${fmt(out.pnl, 2)} USD (${out.roePct >= 0 ? "+" : ""}${fmt(out.roePct, 1)}%)`
          : ""}
      </span>
      {pastLiq && (
        <span className="warn small full">
          This stop is past the liquidation price (≈{" "}
          {price(liq, c.product?.tick_size)}): you would be liquidated first.
        </span>
      )}
    </div>
  );
}

/** Reward:risk of the bracket, before and after round-trip fees, and the auto take-profit. */
export function RewardRiskRow({
  c,
  takeProfit,
  rr,
  autoTp,
  onPrefs,
  defaultStopPct,
  onDefaultStop,
}: {
  c: CalcInputs;
  takeProfit: number | null;
  rr: number;
  autoTp: boolean;
  onPrefs: (p: { rr: number; autoTp: boolean }) => void;
  defaultStopPct?: number | null;
  onDefaultStop?: () => void;
}) {
  const fee = feeRate(c.product, c.postOnly);
  const v =
    c.entry && c.stop && takeProfit
      ? rewardRisk(c.entry, c.stop, takeProfit, fee)
      : null;
  // fees taking a quarter or more of the planned edge is worth a warning
  const weak = v !== null && v.net < v.gross * 0.75;
  return (
    <div className="rr-row">
      {defaultStopPct ? (
        <button
          type="button"
          className="small-btn"
          onClick={onDefaultStop}
          disabled={!c.entry}
        >
          Stop-loss at the default {defaultStopPct}% (Risk page)
        </button>
      ) : null}
      <label className="check">
        <input
          type="checkbox"
          checked={autoTp}
          onChange={(e) => onPrefs({ rr, autoTp: e.target.checked })}
        />{" "}
        Take-profit at 1:
        <RrInput rr={rr} onRr={(x) => onPrefs({ rr: x, autoTp })} /> from the
        stop
      </label>
      <span className={`small ${weak ? "warn" : "muted"}`} data-testid="rr">
        {v
          ? `R:R 1:${fmt(v.gross, 2)} · after fees 1:${fmt(v.net, 2)}${weak ? " (fees take much of the edge: a wider stop and target, or maker limit orders, keep more)" : ""}`
          : "Set a stop-loss to see the reward:risk."}
      </span>
    </div>
  );
}

/** The reward : risk box. It keeps what was typed ("1." on the way to "1.5", or empty) and
 * passes on every valid number; on leaving the box it shows the value in use. */
function RrInput({ rr, onRr }: { rr: number; onRr: (x: number) => void }) {
  const [text, setText] = useState(String(rr));
  const [editing, setEditing] = useState(false);
  return (
    <input
      className="rr-input"
      aria-label="Reward to risk"
      inputMode="decimal"
      value={editing ? text : String(rr)}
      onFocus={() => {
        setText(String(rr));
        setEditing(true);
      }}
      onBlur={() => setEditing(false)}
      onChange={(e) => {
        const raw = e.target.value.replace(",", ".");
        setText(raw);
        const x = Number(raw);
        if (/^\d*\.?\d*$/.test(raw) && x > 0 && x <= 100) onRr(x);
      }}
    />
  );
}
