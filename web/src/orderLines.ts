/** Order lines on the chart: what to draw for open orders (limit, SL, TP, and the SL / TP a
 * pending entry will get when it fills), and which can be dragged to modify the order. */
import type { Dec, Order } from "./api";

export interface LineSpec {
  price: number;
  color: string;
  title: string;
  dashed: "dash" | "dot" | "solid";
  /** set when dragging the line modifies the order (Modify: limit or trigger price) */
  drag?: {
    orderId: number;
    symbol: string;
    field: "limit_price" | "stop_price";
    label: string;
  };
}

export const SL_COLOR = "#ff5353";
export const TP_COLOR = "#3fb68b";
const n = (v: Dec | undefined | null): number | null => {
  const x = v === null || v === undefined || v === "" ? NaN : Number(v);
  return Number.isFinite(x) && x > 0 ? x : null;
};

export type OrderWithBracket = Order & {
  bracket_stop_loss_price?: Dec | null;
  bracket_take_profit_price?: Dec | null;
};

export function orderLines(
  orders: OrderWithBracket[],
  sym: string,
): LineSpec[] {
  const out: LineSpec[] = [];
  for (const o of orders) {
    if (o.symbol !== sym) continue;
    const size = n(o.unfilled_size) ?? n(o.size) ?? 0;
    const stop = n(o.stop_price);
    const limit = n(o.limit_price);
    if (stop !== null) {
      const sl = o.stop_order_type === "stop_loss_order";
      const tp = o.stop_order_type === "take_profit_order";
      const label = sl ? "SL" : tp ? "TP" : `${o.side} trigger`;
      out.push({
        price: stop,
        color: sl ? SL_COLOR : tp ? TP_COLOR : "#e3b341",
        title: `${label} ${size}`,
        dashed: "dot",
        drag: { orderId: o.id, symbol: o.symbol, field: "stop_price", label },
      });
    } else if (limit !== null) {
      const label = `${o.side} limit`;
      out.push({
        price: limit,
        color: o.side === "buy" ? TP_COLOR : SL_COLOR,
        title: `${label} ${size}`,
        dashed: "dash",
        drag: { orderId: o.id, symbol: o.symbol, field: "limit_price", label },
      });
    }
    // the stop-loss / take-profit this entry gets when it fills (edit in Orders for now)
    const bsl = n(o.bracket_stop_loss_price);
    const btp = n(o.bracket_take_profit_price);
    if (bsl !== null)
      out.push({
        price: bsl,
        color: SL_COLOR,
        title: "SL on fill",
        dashed: "dash",
      });
    if (btp !== null)
      out.push({
        price: btp,
        color: TP_COLOR,
        title: "TP on fill",
        dashed: "dash",
      });
  }
  return out;
}

/** The draggable line nearest to y (pixels), within `px`; coordinates from the chart. */
export function lineAt(
  specs: LineSpec[],
  y: number,
  toY: (price: number) => number | null,
  px = 8,
): LineSpec | null {
  let best: LineSpec | null = null;
  let bestD = px;
  for (const s of specs) {
    if (!s.drag) continue;
    const ly = toY(s.price);
    if (ly === null) continue;
    const d = Math.abs(ly - y);
    if (d <= bestD) {
      best = s;
      bestD = d;
    }
  }
  return best;
}

export function roundToTick(price: number, tick: number | null): number {
  if (!tick) return Math.round(price * 100) / 100;
  const k = Math.round(price / tick);
  return Number((k * tick).toFixed(Math.max(0, -Math.floor(Math.log10(tick)))));
}
