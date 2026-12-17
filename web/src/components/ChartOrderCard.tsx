import { useState } from "react";
import {
  patch,
  post,
  type Dec,
  type Order,
  type Pnl,
  type Position,
  type Product,
  type Quote,
} from "../api";
import type { Preset } from "./BracketPresets";
import { canBreakeven, roundToTick, unrealizedPnl } from "../calc";
import { fmt, num, outcome, price } from "../format";
import { useAction, useMark, useQuery } from "../hooks";
import { OrderSheet } from "../pages/QuickTrade";
import { ErrorText, toast } from "./ui";

/** "+$12.30" / "−$4.10" / "—". */
export function usd(v: number | null | undefined): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return "—";
  if (Math.abs(v) < 0.005) return "$0.00";
  return `${v >= 0 ? "+" : "−"}$${fmt(Math.abs(v))}`;
}
const cls = (v: number | null | undefined) =>
  v === null || v === undefined || Math.abs(v) < 0.005 ? "muted" : v > 0 ? "pos" : "neg";

/** Today's PnL for the full-screen chart's top line: realized today (`/pnl?period=day`), every
 * open position's live PnL (this symbol at the live mark) and the two together. */
export function TodayPnl({ sym, product }: { sym: string; product?: Product }) {
  const mark = useMark(sym);
  const pnl = useQuery<Pnl>("/pnl?period=day", {
    topics: ["fills", "positions"],
    pollMs: 30_000,
  });
  const positions = useQuery<Position[]>("/positions", {
    topics: ["positions"],
    pollMs: 15_000,
  });
  const open = positions.data
    ? positions.data.reduce((acc, x) => {
        const v =
          x.symbol === sym && mark
            ? unrealizedPnl(x.size, x.entry_price, mark, product)
            : num(x.unrealized_pnl);
        return acc + (v ?? 0);
      }, 0)
    : null;
  const realized = num(pnl.data?.realized_pnl_gross);
  const total = realized === null || open === null ? null : realized + open;
  return (
    <span className="today-pnl" data-testid="today-pnl">
      <span>
        <span className="muted">Realized today</span>{" "}
        <b className={cls(realized)} data-testid="co-realized">
          {usd(realized)}
        </b>
      </span>
      <span>
        <span className="muted">Open</span>{" "}
        <b className={cls(open)} data-testid="co-open">
          {usd(open)}
        </b>
      </span>
      <span>
        <span className="muted">Total</span> <b className={cls(total)}>{usd(total)}</b>
      </span>
    </span>
  );
}

/**
 * The full-screen chart's order card (top right): the open position with its
 * live PnL, stop-loss / take-profit and Close buttons, and LONG / SHORT. LONG / SHORT open the
 * Quick Trade order sheet (preview, Risk's refusal fixes, hold to confirm); every order goes
 * through Risk -> Execution with its stop-loss and take-profit attached.
 */
export function ChartOrderCard({ sym, product }: { sym: string; product?: Product }) {
  const quote = useQuery<Quote>(`/market/quote/${encodeURIComponent(sym)}`, {
    pollMs: 5000,
  });
  const mark = useMark(sym) ?? num(quote.data?.mark_price);
  const positions = useQuery<Position[]>("/positions", {
    topics: ["positions"],
    pollMs: 15_000,
  });
  const orders = useQuery<Order[]>("/orders/open", { topics: ["orders"], pollMs: 15_000 });
  const limits = useQuery<Record<string, unknown>>(
    `/risk-limits?symbol=${encodeURIComponent(sym)}`,
  );
  const presets = useQuery<{ presets: Preset[] }>("/bracket-presets");
  const [sheet, setSheet] = useState<"buy" | "sell" | null>(null);
  const [size, setSize] = useState<string | null>(null);
  const a = useAction();
  const tick = product?.tick_size;
  const cv = num(product?.contract_value) ?? 1;

  const pos = positions.data?.find((p) => p.symbol === sym && Number(p.size) !== 0);
  const mine = (orders.data ?? []).filter((o) => o.symbol === sym);
  const slOrder = mine.find((o) => o.stop_order_type === "stop_loss_order");
  const tpOrder = mine.find((o) => o.stop_order_type === "take_profit_order");
  const upnl = pos
    ? unrealizedPnl(pos.size, pos.entry_price, mark ?? pos.mark_price, product)
    : null;
  const marginN = num(pos?.margin);
  const long = pos ? Number(pos.size) > 0 : true;
  const beOk = !!pos && canBreakeven(pos.size, pos.entry_price, mark ?? pos.mark_price);
  const lots = pos ? Math.abs(Number(pos.size)) : 0;
  // what the stop-loss / take-profit would make or lose from the entry
  const legUsd = (p: Dec | undefined) => {
    const e = num(pos?.entry_price);
    const v = num(p);
    if (e === null || v === null || !pos) return null;
    return (long ? v - e : e - v) * lots * cv;
  };
  const preset = presets.data?.presets.find((p) => p.symbol === sym);
  const stopPct = num(limits.data?.default_stop_pct as Dec) ?? 0.5;
  const rr = num(limits.data?.reward_risk as Dec) ?? 2;
  const slPts = num(preset?.stop_points) ?? ((mark ?? 0) * stopPct) / 100;
  const tpPts = num(preset?.target_points) ?? slPts * rr;
  const defaultSize = Math.max(
    1,
    Math.floor(Number(limits.data?.default_order_size) || 0) || 1,
  );
  const sizeN = Math.max(1, Math.floor(Number(size ?? defaultSize) || 0) || 1);
  const step = Math.max(1, Math.round(defaultSize / 10) || 1);

  const close = (percent: number) =>
    a.run(async () => {
      const r = await post<{ status: string; reject_reason?: string | null; error?: string | null }>(
        `/positions/${encodeURIComponent(sym)}/close?wait_s=6`,
        { percent },
      );
      toast(
        r.status === "done" ? "ok" : "error",
        `Close ${percent}% ${sym}: ${outcome(r)}`,
      );
    });
  const breakeven = () =>
    a.run(async () => {
      if (!slOrder || !pos) return;
      const r = await patch<{ status: string; reject_reason?: string | null; error?: string | null }>(
        `/orders/${slOrder.id}`,
        { symbol: sym, stop_price: roundToTick(Number(pos.entry_price), tick) },
      );
      toast(
        r.status === "done" ? "ok" : "error",
        `Stop-loss to breakeven: ${outcome(r)}`,
      );
    });

  return (
    <aside className="chart-order" aria-label="Order card" data-testid="chart-order">
      {pos ? (
        <div className="co-pos" data-testid="co-position">
          <div className="co-pos-head">
            <span className={`co-side ${long ? "buy" : "sell"}`}>
              {long ? "LONG" : "SHORT"}
            </span>
            <b>{fmt(lots, 0)}</b> @ {price(pos.entry_price, tick)}
            <span className={`co-upnl ${cls(upnl)}`}>
              {usd(upnl)}
              {upnl !== null && marginN ? (
                <small> ({fmt((upnl / marginN) * 100, 1)}%)</small>
              ) : null}
            </span>
          </div>
          <div className="co-legs small">
            <span>
              SL {slOrder ? price(slOrder.stop_price, tick) : <b className="warn">none</b>}
              {slOrder && (
                <span className={cls(legUsd(slOrder.stop_price))}>
                  {" "}
                  {usd(legUsd(slOrder.stop_price))}
                </span>
              )}
            </span>
            <span>
              TP {tpOrder ? price(tpOrder.stop_price, tick) : <b className="warn">none</b>}
              {tpOrder && (
                <span className={cls(legUsd(tpOrder.stop_price))}>
                  {" "}
                  {usd(legUsd(tpOrder.stop_price))}
                </span>
              )}
            </span>
          </div>
          <div className="co-actions">
            <button type="button" className="small-btn" onClick={() => void close(50)} disabled={a.busy}>
              Close 50%
            </button>
            <button
              type="button"
              className="small-btn danger"
              onClick={() => void close(100)}
              disabled={a.busy}
            >
              Close
            </button>
            <button
              type="button"
              className="small-btn"
              onClick={() => void breakeven()}
              disabled={a.busy || !slOrder || !beOk}
              title={
                beOk
                  ? "Move the stop-loss to your entry price"
                  : `Possible once price is ${long ? "above" : "below"} your entry`
              }
            >
              SL → BE
            </button>
          </div>
        </div>
      ) : (
        <p className="muted small co-none">No {sym} position.</p>
      )}

      <div className="co-new">
      <div className="co-order">
        <span className="co-size">
          <span className="muted small">Size</span>
          <button
            type="button"
            aria-label="Size minus"
            onClick={() => setSize(String(Math.max(1, sizeN - step)))}
          >
            −
          </button>
          <input
            inputMode="numeric"
            aria-label="Order size (lots)"
            value={size ?? String(defaultSize)}
            onChange={(e) => setSize(e.target.value)}
          />
          <button type="button" aria-label="Size plus" onClick={() => setSize(String(sizeN + step))}>
            +
          </button>
        </span>
        <span className="muted small co-brk">
          SL {fmt(slPts, 0)} / TP {fmt(tpPts, 0)} pts ·{" "}
          <span className="neg">−${fmt(slPts * sizeN * cv)}</span> /{" "}
          <span className="pos">+${fmt(tpPts * sizeN * cv)}</span>
        </span>
      </div>
      <div className="co-buttons">
        <button type="button" className="co-buy" disabled={!mark} onClick={() => setSheet("buy")}>
          LONG
        </button>
        <button type="button" className="co-sell" disabled={!mark} onClick={() => setSheet("sell")}>
          SHORT
        </button>
      </div>
      <ErrorText error={a.error} />
      </div>
      {sheet && (
        <OrderSheet
          side={sheet}
          sym={sym}
          product={product}
          quote={quote.data}
          mark={mark ?? null}
          defaultSize={sizeN}
          slDefault={slPts}
          tpDefault={tpPts}
          onClose={() => setSheet(null)}
          onLeverage={() => quote.reload()}
        />
      )}
    </aside>
  );
}
