// Order-ticket helpers that work from the leverage: size by margin or % of available margin,
// live cost / liquidation summary, and TP / SL set by return on margin (ROE).
import { useState } from "react";
import type { Product } from "../api";
import {
  contractsForMargin,
  liquidationPrice,
  marginFor,
  notional,
  outcomeAt,
  priceForRoe,
  roundToTick,
} from "../calc";
import { fmt, num, price } from "../format";

export type SizeMode = "contracts" | "margin";

const PCTS = [10, 25, 50, 75, 100];

export interface CalcInputs {
  product?: Product;
  leverage: number | null;
  entry: number | null; // limit / trigger price, else the mark
  available: number | null;
  long: boolean;
  postOnly: boolean;
}

function feeRate(p: Product | undefined, postOnly: boolean): number {
  return (
    num(postOnly ? p?.maker_commission_rate : p?.taker_commission_rate) ?? 0
  );
}

/** Size input: contracts, or USD margin turned into contracts at the current leverage. */
export function Sizing({
  c,
  size,
  onSize,
}: {
  c: CalcInputs;
  size: string;
  onSize: (contracts: string) => void;
}) {
  const [mode, setMode] = useState<SizeMode>("contracts");
  const [margin, setMargin] = useState("");
  const lev = c.leverage ?? 0;
  const fee = feeRate(c.product, c.postOnly);
  const fromMargin = (m: number) =>
    c.entry && lev ? contractsForMargin(m, lev, c.entry, c.product, fee) : 0;
  const setFromMargin = (v: string) => {
    setMargin(v);
    const m = Number(v);
    onSize(m > 0 ? String(fromMargin(m)) : "");
  };
  const n = Number(size) || 0;
  const unit = c.product?.contract_unit_currency ?? "";
  const cv = num(c.product?.contract_value ?? null);
  return (
    <div className="sizing">
      <div className="sizing-head">
        <span>Size</span>
        <div className="seg small" role="radiogroup" aria-label="Size in">
          {(
            [
              ["contracts", "Contracts"],
              ["margin", "Margin (USD)"],
            ] as const
          ).map(([m, label]) => (
            <button
              type="button"
              key={m}
              role="radio"
              aria-checked={mode === m}
              className={mode === m ? "on" : ""}
              onClick={() => setMode(m)}
            >
              {label}
            </button>
          ))}
        </div>
      </div>
      {mode === "contracts" ? (
        <input
          name="size"
          aria-label="Size (contracts)"
          inputMode="numeric"
          value={size}
          onChange={(e) => onSize(e.target.value)}
        />
      ) : (
        <input
          name="margin"
          aria-label="Margin (USD)"
          inputMode="decimal"
          placeholder="USD of margin to use"
          value={margin}
          onChange={(e) => setFromMargin(e.target.value)}
        />
      )}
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
              setFromMargin(((c.available ?? 0) * p) / 100 + "");
            }}
          >
            {p}%
          </button>
        ))}
      </div>
      <p className="muted small sizing-note" data-testid="size-note">
        {mode === "margin"
          ? `= ${fmt(n, 0)} contracts${cv ? ` · ${fmt(n * cv, 4)} ${unit}` : ""} at ${lev || "?"}x`
          : `${cv ? `${fmt(n * cv, 4)} ${unit} · ` : ""}1 contract = ${cv ?? "?"} ${unit}`}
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
