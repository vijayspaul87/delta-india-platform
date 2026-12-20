// Client-side maths and the trade-ticket model. The server re-checks everything (Risk agent);
// these only give fast feedback and live numbers between REST refreshes.
import type { Dec, Order, Product } from "./api";
import { num } from "./format";

export function unrealizedPnl(
  size: Dec,
  entry: Dec,
  mark: Dec,
  product?: Pick<Product, "contract_value" | "notional_type">,
): number | null {
  const s = num(size);
  const e = num(entry);
  const m = num(mark);
  if (s === null || e === null || m === null || e === 0 || m === 0) return null;
  const cv = num(product?.contract_value ?? null) ?? 1;
  if (product?.notional_type === "inverse") return s * cv * (1 / e - 1 / m);
  return s * cv * (m - e);
}

export function liqDistancePct(mark: Dec, liq: Dec): number | null {
  const m = num(mark);
  const l = num(liq);
  if (m === null || l === null || m === 0 || l === 0) return null;
  return (Math.abs(m - l) / m) * 100;
}

export function notional(
  size: number,
  priceValue: number,
  product?: Pick<Product, "contract_value" | "notional_type">,
): number {
  const cv = num(product?.contract_value ?? null) ?? 1;
  return product?.notional_type === "inverse"
    ? Math.abs(size) * cv
    : Math.abs(size) * cv * priceValue;
}

export const KINDS = [
  ["market", "Market"],
  ["limit", "Limit"],
  ["stop_market", "Stop market"],
  ["stop_limit", "Stop limit"],
  ["take_profit_market", "Take-profit market"],
  ["take_profit_limit", "Take-profit limit"],
] as const;
export type Kind = (typeof KINDS)[number][0];

export const hasLimit = (k: Kind) =>
  k === "limit" || k === "stop_limit" || k === "take_profit_limit";
export const isStop = (k: Kind) => k !== "market" && k !== "limit";

export interface Ticket {
  symbol: string;
  side: "buy" | "sell";
  kind: Kind;
  size: string;
  limitPrice: string;
  stopPrice: string;
  tif: "gtc" | "ioc";
  postOnly: boolean;
  reduceOnly: boolean;
  bracket: boolean;
  stopLoss: string;
  takeProfit: string;
  triggerMethod: "" | "mark_price" | "last_traded_price";
  /** the stop-loss follows the price as the trade goes your way (needs a stop-loss);
   * undefined = follow the Risk page switch */
  trail?: boolean;
  /** take part of the profit early (Risk page: % at +R); undefined = follow the Risk page */
  partial?: boolean;
}

export const emptyTicket = (symbol = ""): Ticket => ({
  symbol,
  side: "buy",
  kind: "limit",
  size: "1",
  limitPrice: "",
  stopPrice: "",
  tif: "gtc",
  postOnly: false,
  reduceOnly: false,
  bracket: false,
  stopLoss: "",
  takeProfit: "",
  triggerMethod: "",
});

const posNum = (s: string) => {
  const t = s.trim();
  if (!/^\d*\.?\d+$/.test(t)) return null;
  const n = Number(t);
  return n > 0 ? t : null;
};

export interface Built {
  body: Record<string, unknown> | null;
  errors: string[];
  warnings: string[];
}

/** Ticket -> POST /orders body (same shape as the API's PlaceParams), or errors. */
export function buildOrder(t: Ticket, ref?: number | null): Built {
  const errors: string[] = [];
  const warnings: string[] = [];
  if (!t.symbol) errors.push("choose a symbol");
  const size = t.size.trim();
  if (!/^\d+$/.test(size) || Number(size) <= 0)
    errors.push("size must be a whole number of contracts > 0");
  const body: Record<string, unknown> = {
    symbol: t.symbol,
    side: t.side,
    size: Number(size),
    kind: t.kind,
  };
  if (hasLimit(t.kind)) {
    const p = posNum(t.limitPrice);
    if (!p) errors.push("limit price required");
    else body.limit_price = p;
  }
  if (isStop(t.kind)) {
    const p = posNum(t.stopPrice);
    if (!p) errors.push("trigger (stop) price required");
    else body.stop_price = p;
    if (t.triggerMethod) body.stop_trigger_method = t.triggerMethod;
  }
  if (t.kind === "limit") {
    body.time_in_force = t.tif;
    if (t.postOnly) {
      if (t.tif === "ioc") errors.push("post-only cannot be IOC");
      body.post_only = true;
    }
  }
  if (t.reduceOnly) body.reduce_only = true;
  if (t.bracket) {
    const sl = t.stopLoss.trim() ? posNum(t.stopLoss) : null;
    const tp = t.takeProfit.trim() ? posNum(t.takeProfit) : null;
    if (t.stopLoss.trim() && !sl)
      errors.push("stop-loss must be a positive number");
    if (t.takeProfit.trim() && !tp)
      errors.push("take-profit must be a positive number");
    if (!sl && !tp) errors.push("bracket needs a stop-loss and/or take-profit");
    if (sl) body.bracket_stop_loss_price = sl;
    if (tp) body.bracket_take_profit_price = tp;
    if (sl && !t.reduceOnly) {
      if (t.trail !== undefined) body.trail = t.trail;
      if (t.partial !== undefined) body.partial = t.partial;
    }
    const entry =
      num(
        (body.limit_price as string) ?? (body.stop_price as string) ?? null,
      ) ??
      ref ??
      null;
    if (entry) {
      const long = t.side === "buy";
      if (sl && (long ? Number(sl) >= entry : Number(sl) <= entry))
        warnings.push(
          `stop-loss is on the wrong side of ${entry} for a ${long ? "long" : "short"}`,
        );
      if (tp && (long ? Number(tp) <= entry : Number(tp) >= entry))
        warnings.push(
          `take-profit is on the wrong side of ${entry} for a ${long ? "long" : "short"}`,
        );
    }
  }
  const lp = num((body.limit_price as string) ?? null);
  if (lp && ref && Math.abs(lp - ref) / ref > 0.03)
    warnings.push(
      `limit price is ${((Math.abs(lp - ref) / ref) * 100).toFixed(1)}% from the mark`,
    );
  return { body: errors.length ? null : body, errors, warnings };
}

/** Large orders get a second confirmation step (PLAN.md section 7). */
export function needsSecondConfirm(
  notionalValue: number | null,
  threshold: number,
): boolean {
  return notionalValue !== null && notionalValue > threshold;
}

/** What an order does to the position in its symbol: "adds" when it increases the size on
 * the same side (the case worth a second look), "flips" when it crosses to the other side. */
export function positionEffect(
  current: number,
  side: "buy" | "sell",
  size: number,
  reduceOnly = false,
): { after: number; adds: boolean; flips: boolean; text: string } {
  const delta = side === "buy" ? size : -size;
  let after = current + delta;
  if (reduceOnly && Math.sign(after) !== Math.sign(current)) after = 0; // reduce-only never flips
  const adds = current !== 0 && Math.sign(delta) === Math.sign(current);
  const flips =
    current !== 0 && after !== 0 && Math.sign(after) !== Math.sign(current);
  const word = (n: number) =>
    n > 0 ? `long ${n}` : n < 0 ? `short ${-n}` : "flat";
  const text =
    current === 0
      ? `Opens ${word(after)}.`
      : adds
        ? `You already hold ${word(current)}; this makes it ${word(after)}.`
        : flips
          ? `Closes your ${word(current)} and opens ${word(after)}.`
          : after === 0
            ? `Closes your ${word(current)}.`
            : `Reduces your ${word(current)} to ${word(after)}.`;
  return { after, adds, flips, text };
}

// ---------------------------------------------------------------- leverage maths (ticket)
// Vanilla (USD-margined) contracts, as Delta India lists: notional = size x contract value x
// price, margin = notional / leverage. Estimates only: the server's preview and Delta decide.

type Contract = Pick<Product, "contract_value" | "notional_type">;

/** USD notional of one contract at `price`. */
export function contractNotional(price: number, product?: Contract): number {
  const cv = num(product?.contract_value ?? null) ?? 1;
  return product?.notional_type === "inverse" ? cv : cv * price;
}

/** Whole contracts that `margin` buys at `leverage`, keeping room for the entry fee. */
export function contractsForMargin(
  margin: number,
  leverage: number,
  price: number,
  product?: Contract,
  feeRate = 0,
): number {
  const per = contractNotional(price, product);
  if (!(margin > 0 && leverage > 0 && per > 0)) return 0;
  return Math.max(
    0,
    Math.floor(margin / (per * (1 / leverage + feeRate)) + 1e-9),
  );
}

/** Initial margin for `size` contracts. */
export function marginFor(
  size: number,
  leverage: number,
  price: number,
  product?: Contract,
): number | null {
  if (!(leverage > 0)) return null;
  return notional(size, price, product) / leverage;
}

/** Isolated-margin liquidation estimate (same formula as the server's preview). */
export function liquidationPrice(
  entry: number,
  leverage: number,
  mmPct: number,
  long: boolean,
): number | null {
  if (!(entry > 0 && leverage > 0)) return null;
  const im = 1 / leverage;
  const mm = mmPct / 100;
  const liq = long ? entry * (1 - im + mm) : entry * (1 + im - mm);
  return liq > 0 ? liq : null;
}

/** Price at which the position shows `roePct` % return on its margin (negative = loss). */
export function priceForRoe(
  entry: number,
  leverage: number,
  roePct: number,
  long: boolean,
): number {
  const move = roePct / 100 / leverage;
  return entry * (1 + (long ? move : -move));
}

/** Return on margin (%) and PnL (USD) if the position is closed at `exit`. */
export function outcomeAt(
  entry: number,
  exit: number,
  size: number,
  leverage: number,
  long: boolean,
  product?: Contract,
): { roePct: number; pnl: number } {
  const per = num(product?.contract_value ?? null) ?? 1;
  const pnl = size * per * (exit - entry) * (long ? 1 : -1);
  const margin = (size * per * entry) / leverage;
  return { pnl, roePct: margin > 0 ? (pnl / margin) * 100 : 0 };
}

/** Rounds a price to the nearest multiple of the product tick. */
export function roundToTick(price: number, tick?: Dec): string {
  const t = num(tick ?? null);
  if (!t) return String(Number(price.toFixed(8)));
  const decimals = Math.max(0, (String(t).split(".")[1] ?? "").length);
  return (Math.round(price / t) * t).toFixed(decimals);
}

/** Rounds a contract count down to a multiple of the lot step (e.g. 500). */
export function roundDownToStep(contracts: number, step: number): number {
  const s = step > 0 ? Math.floor(step) : 1;
  return Math.max(0, Math.floor(contracts / s + 1e-9) * s);
}

/** Contracts so that hitting the stop loses about `riskUsd` (fees not included), in lots. */
export function contractsForRisk(
  riskUsd: number,
  entry: number,
  stop: number,
  product?: Contract,
  step = 1,
): number {
  const cv = num(product?.contract_value ?? null) ?? 1;
  const perContract = Math.abs(entry - stop) * cv;
  if (!(riskUsd > 0 && perContract > 0)) return 0;
  return roundDownToStep(riskUsd / perContract, step);
}

/** Take-profit at `ratio` times the stop distance (1:2 -> ratio 2). */
export function takeProfitForRatio(
  entry: number,
  stop: number,
  ratio: number,
): number {
  // long: stop below entry, target above by ratio x the distance; short: the mirror
  return entry + (entry - stop) * ratio;
}

/** Reward:risk before and after round-trip fees (taker both ways unless given). */
export function rewardRisk(
  entry: number,
  stop: number,
  target: number,
  feeRate: number,
): { gross: number; net: number } | null {
  const risk = Math.abs(entry - stop);
  const reward = Math.abs(target - entry);
  if (!(risk > 0)) return null;
  const netRisk = risk + feeRate * (entry + stop);
  const netReward = reward - feeRate * (entry + target);
  return { gross: reward / risk, net: netReward / netRisk };
}

export interface Protection {
  sl: number | null;
  tp: number | null;
  slCount: number;
  tpCount: number;
}

/** The stop-loss and take-profit protecting a position, from its open orders: orders on the
 * other side that are bracket legs (stop_loss_order / take_profit_order), reduce-only stops
 * (a stop on the losing side is a stop-loss, on the winning side a take-profit) or
 * reduce-only limit exits on the winning side. The nearest of each is shown. */
export function protection(
  symbol: string,
  size: number,
  orders: Pick<
    Order,
    | "symbol"
    | "side"
    | "stop_order_type"
    | "stop_price"
    | "limit_price"
    | "reduce_only"
    | "state"
  >[],
  ref: number | null,
): Protection {
  const out: Protection = { sl: null, tp: null, slCount: 0, tpCount: 0 };
  if (!size) return out;
  const long = size > 0;
  const exitSide = long ? "sell" : "buy";
  const sls: number[] = [];
  const tps: number[] = [];
  for (const o of orders) {
    if (
      o.symbol !== symbol ||
      o.side !== exitSide ||
      !["open", "pending"].includes(o.state)
    )
      continue;
    const stop = num(o.stop_price);
    const lim = num(o.limit_price);
    if (o.stop_order_type === "stop_loss_order" && stop) sls.push(stop);
    else if (o.stop_order_type === "take_profit_order" && stop) tps.push(stop);
    else if (o.reduce_only && stop && ref) {
      const losingSide = long ? stop < ref : stop > ref;
      (losingSide ? sls : tps).push(stop);
    } else if (
      o.reduce_only &&
      !stop &&
      lim &&
      ref &&
      (long ? lim > ref : lim < ref)
    )
      tps.push(lim);
  }
  // nearest to the price: the highest stop / lowest target for a long, the reverse for a short
  if (sls.length) out.sl = long ? Math.max(...sls) : Math.min(...sls);
  if (tps.length) out.tp = long ? Math.min(...tps) : Math.max(...tps);
  out.slCount = sls.length;
  out.tpCount = tps.length;
  return out;
}

/** A stop at the entry price is only possible once price is past the entry on the winning side
 * (above it for a long, below for a short): otherwise the stop would trigger at once and Delta
 * refuses it (immediate_execution_stop_order). */
export function canBreakeven(size: Dec, entry: Dec, mark: Dec): boolean {
  const s = Number(size);
  const e = Number(entry);
  const m = Number(mark);
  if (!s || !Number.isFinite(e) || !Number.isFinite(m)) return false;
  return s > 0 ? m > e : m < e;
}

/** A typed lot count as a whole number: digits only ("1e3", "0x10", "1.5" and "" are 0). */
export function wholeLots(v: string | number): number {
  const t = String(v).trim();
  return /^\d{1,9}$/.test(t) ? Number(t) : 0;
}
