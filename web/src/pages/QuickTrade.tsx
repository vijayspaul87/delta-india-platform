import { toBody } from "../components/toBody";
import { useEffect, useMemo, useRef, useState } from "react";
import type { BotStatus } from "./Bot";
import { del, newKey, patch, post, type AppConfig, type Candle, type Dec, type Order, type Position, type Preview, type IntentResult, type Product, type Quote } from "../api";
import type { Preset } from "../components/BracketPresets";
import { leverageChoices, RiskFixes } from "../components/RiskFixes";
import { OddsLine } from "../components/OddsLine";
import { BadHourNotice, hourCleared, PlanBoxes } from "../components/PlanBoxes";
import { Badge, ErrorText, NoRows, toast } from "../components/ui";
import { canBreakeven, roundToTick, unrealizedPnl, wholeLots } from "../calc";
import { fmt, num, outcome, price, signed } from "../format";
import { useAction, useDebounced, useMark, useQuery } from "../hooks";
import { navigate } from "../router";

/** Phones: is the screen narrow (follows rotation / resizing)? */
export function useIsPhone(maxWidth = 800): boolean {
  const q = `(max-width: ${maxWidth}px)`;
  const [m, setM] = useState(() => typeof window !== "undefined" && window.matchMedia(q).matches);
  useEffect(() => {
    const mq = window.matchMedia(q);
    const on = () => setM(mq.matches);
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, [q]);
  return m;
}

export interface SheetCalc {
  entry: number;
  sl: number;
  tp: number;
  riskUsd: number;
  rewardUsd: number;
  feesUsd: number;
  rrAfterFees: number;
  perPointUsd: number;
}

/** Prices and USD for an order: linear contracts, PnL = lots x contract value x points.
 *  Fees: entry at the maker (limit) or taker (market) rate, take-profit maker, stop taker. */
export function sheetCalc(
  side: "buy" | "sell",
  entry: number,
  size: number,
  slPts: number,
  tpPts: number,
  cv: number,
  maker: number,
  taker: number,
  market: boolean,
): SheetCalc {
  const d = side === "buy" ? 1 : -1;
  const sl = entry - d * slPts;
  const tp = entry + d * tpPts;
  const q = size * cv; // coins
  const feeIn = q * entry * (market ? taker : maker);
  const feeTp = q * tp * maker;
  const feeSl = q * sl * taker;
  const riskUsd = slPts * q;
  const rewardUsd = tpPts * q;
  return {
    entry,
    sl,
    tp,
    riskUsd,
    rewardUsd,
    feesUsd: feeIn + feeSl,
    rrAfterFees: riskUsd > 0 ? (rewardUsd - feeIn - feeTp) / (riskUsd + feeIn + feeSl) : 0,
    perPointUsd: q,
  };
}

function Sparkline({ candles }: { candles: Candle[] | undefined }) {
  const pts = (candles ?? []).map((c) => Number(c.close)).filter(Number.isFinite);
  if (pts.length < 2) return <div className="qt-spark empty" />;
  const lo = Math.min(...pts);
  const hi = Math.max(...pts);
  const w = 300;
  const h = 64;
  const xy = pts.map((p, i) => `${((i / (pts.length - 1)) * w).toFixed(1)},${(h - ((p - lo) / (hi - lo || 1)) * h).toFixed(1)}`);
  const up = (pts.at(-1) ?? 0) >= (pts[0] ?? 0);
  return (
    <svg className={`qt-spark ${up ? "up" : "down"}`} viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" aria-hidden="true">
      <polyline points={xy.join(" ")} fill="none" strokeWidth="2" />
    </svg>
  );
}

/** Press and hold ~0.9 s to confirm (no accidental taps). */
function HoldButton({ label, side, disabled, onConfirm }: { label: string; side: "buy" | "sell"; disabled: boolean; onConfirm: () => void }) {
  const [p, setP] = useState(0);
  // the latest order and gate, read by the running hold
  const confirm = useRef(onConfirm);
  const off = useRef(disabled);
  useEffect(() => {
    confirm.current = onConfirm;
    off.current = disabled;
  });
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);
  const stop = () => {
    if (timer.current) clearInterval(timer.current);
    timer.current = null;
    setP(0);
  };
  const start = () => {
    if (disabled || timer.current) return;
    const t0 = Date.now();
    timer.current = setInterval(() => {
      if (off.current) return stop(); // a refusal or warning arrived during the hold
      const v = Math.min(1, (Date.now() - t0) / 900);
      setP(v);
      if (v >= 1) {
        stop();
        if (navigator.vibrate) navigator.vibrate(30);
        confirm.current(); // the order as it is now, not as it was at the first touch
      }
    }, 30);
  };
  useEffect(() => stop, []);
  return (
    <button
      type="button"
      className={`qt-hold ${side}`}
      disabled={disabled}
      onPointerDown={start}
      onPointerUp={stop}
      onPointerLeave={stop}
      onPointerCancel={stop}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          onConfirm(); // keyboard users: Enter confirms
        }
      }}
      onContextMenu={(e) => e.preventDefault()}
    >
      <span className="qt-hold-fill" style={{ width: `${p * 100}%` }} />
      <span className="qt-hold-label">{p > 0 ? "Keep holding…" : label}</span>
    </button>
  );
}

function Stepper({ label, value, onChange, step, suffix }: { label: string; value: string; onChange: (v: string) => void; step: number; suffix?: string }) {
  const n = Number(value) || 0;
  const dec = (x: number) => String(Math.max(0, Math.round((x + Number.EPSILON) * 1e8) / 1e8));
  return (
    <label className="qt-step">
      <span className="muted small">{label}</span>
      <span className="qt-step-row">
        <button type="button" aria-label={`${label} minus`} onClick={() => onChange(dec(n - step))}>
          −
        </button>
        <input inputMode="decimal" aria-label={label} value={value} onChange={(e) => onChange(e.target.value)} />
        <button type="button" aria-label={`${label} plus`} onClick={() => onChange(dec(n + step))}>
          +
        </button>
      </span>
      {suffix && <span className="muted small">{suffix}</span>}
    </label>
  );
}

function LeveragePicker({
  sym,
  current,
  productMax,
  riskMax,
  onChanged,
}: {
  sym: string;
  current: number | null;
  productMax: number | null;
  riskMax: number | null;
  onChanged: () => void;
}) {
  const a = useAction();
  const choices = leverageChoices(productMax, riskMax);
  const over = current !== null && riskMax !== null && current > riskMax;
  const set = (x: number) =>
    a.run(async () => {
      const r = await post<IntentResult>("/leverage?wait_s=8", { symbol: sym, leverage: String(x) });
      toast(r.status === "done" ? "ok" : "error", `Leverage ${x}x: ${outcome(r)}`);
      onChanged();
    });
  return (
    <div className="qt-lev">
      <span className={`small ${over ? "neg" : "muted"}`}>
        Leverage {current === null ? "—" : `${fmt(current, 0)}x`}
        {riskMax !== null ? ` · your limit ${fmt(riskMax, 0)}x` : ""}
      </span>
      <div className="qt-lev-row" role="group" aria-label="Leverage">
        {choices.map((x) => (
          <button key={x} type="button" className={current === x ? "on" : ""} disabled={a.busy} onClick={() => void set(x)}>
            {x}x
          </button>
        ))}
      </div>
    </div>
  );
}

export function OrderSheet({
  side: side0,
  sym,
  product,
  quote,
  mark,
  defaultSize,
  slDefault,
  tpDefault,
  onClose,
  onLeverage,
  aside = false,
}: {
  /** a panel on the right (the full-screen chart), not a sheet at the bottom */
  aside?: boolean;
  side: "buy" | "sell";
  sym: string;
  product: Product | undefined;
  quote: Quote | undefined;
  mark: number | null;
  defaultSize: number;
  slDefault: number;
  tpDefault: number;
  onClose: () => void;
  onLeverage: () => void;
}) {
  const tick = product?.tick_size;
  const tickN = num(tick) ?? 0.5;
  const [side, setSide] = useState(side0);
  const [kind, setKind] = useState<"market" | "limit">("market");
  const passive = side === "buy" ? quote?.best_bid : quote?.best_ask;
  const [limit, setLimit] = useState(() => String(num(passive) ?? mark ?? ""));
  const [size, setSize] = useState(String(defaultSize));
  const [slPts, setSlPts] = useState(roundToTick(slDefault, tick));
  const [tpPts, setTpPts] = useState(roundToTick(tpDefault, tick));
  const [result, setResult] = useState<string | null>(null);
  const [trail, setTrail] = useState<boolean | undefined>(undefined);
  const [partial, setPartial] = useState<boolean | undefined>(undefined);
  const [hourOk, setHourOk] = useState(false); // "Trade anyway" in one of your losing hours
  const limits = useQuery<Record<string, unknown>>(`/risk-limits?symbol=${encodeURIComponent(sym)}`);
  const a = useAction();
  const cv = num(product?.contract_value) ?? 1;
  const entry = kind === "market" ? mark : num(limit);
  const sizeN = wholeLots(size);
  const c =
    entry && sizeN > 0 && Number(slPts) > 0 && Number(tpPts) > 0
      ? sheetCalc(side, entry, sizeN, Number(slPts), Number(tpPts), cv, num(product?.maker_commission_rate) ?? 0.0002, num(product?.taker_commission_rate) ?? 0.0005, kind === "market")
      : null;
  const body = c
    ? {
        symbol: sym,
        side,
        size: sizeN,
        kind,
        ...(kind === "limit" ? { limit_price: roundToTick(c.entry, tick) } : {}),
        bracket_stop_loss_price: roundToTick(c.sl, tick),
        bracket_take_profit_price: roundToTick(c.tp, tick),
        ...(trail !== undefined ? { trail } : {}),
        ...(partial !== undefined ? { partial } : {}),
      }
    : null;
  const key = useDebounced(body ? JSON.stringify(body) : null, 400);
  const [recheck, setRecheck] = useState(0);
  const [pv, setPv] = useState<{ key: string; p: Preview | null; err: string | null } | null>(null);
  useEffect(() => {
    if (!key) return;
    let live = true;
    post<Preview>("/orders/preview", JSON.parse(key), { noStepUp: true })
      .then((p) => live && setPv({ key, p, err: null }))
      .catch((e: unknown) => live && setPv({ key, p: null, err: e instanceof Error ? e.message : String(e) }));
    return () => {
      live = false;
    };
  }, [key, recheck]);
  const preview = pv && pv.key === key ? pv.p : null;
  // One Idempotency-Key per order (symbol, side, size, type, limit) until it has a final
  // answer: a second hold after a lost reply or a slow exchange asks about the SAME order
  // instead of placing another one.
  const idem = useRef<{ sig: string; key: string } | null>(null);
  const place = () =>
    a.run(async () => {
      if (!body) return;
      const sig = [sym, side, sizeN, kind, kind === "limit" ? body.limit_price : ""].join("|");
      if (idem.current?.sig !== sig) idem.current = { sig, key: newKey() };
      setResult("Sending…");
      let r: { status: string; reject_reason?: string | null; error?: string | null };
      try {
        r = await post("/orders?wait_s=6", body, { idempotencyKey: idem.current.key });
      } catch (e) {
        setResult("No answer: it may have been sent. Hold again to check (it will not be placed twice).");
        throw e;
      }
      const final = ["done", "rejected", "failed"].includes(r.status);
      if (final) idem.current = null;
      const msg =
        r.status === "done"
          ? "Placed ✓"
          : r.status === "rejected"
            ? `Refused by Risk: ${r.reject_reason ?? ""}`
            : r.status === "failed"
              ? `Exchange refused: ${r.error ?? ""}`
              : `Sent, still ${r.status}: not placed twice if you hold again`;
      setResult(msg);
      toast(r.status === "done" ? "ok" : final ? "error" : "info", `${side === "buy" ? "LONG" : "SHORT"} ${sizeN} ${sym}: ${msg}`);
      if (r.status === "done") setTimeout(onClose, 900);
    });
  const long = side === "buy";
  return toBody(
    <div className={aside ? "qt-side" : undefined}>
    <div className="qt-sheet-wrap" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="qt-sheet" role="dialog" aria-label="New order">
        <div className="qt-grab" />
        <div className="qt-seg">
          <button type="button" className={long ? "on buy" : ""} onClick={() => setSide("buy")}>
            LONG
          </button>
          <button type="button" className={!long ? "on sell" : ""} onClick={() => setSide("sell")}>
            SHORT
          </button>
        </div>
        <div className="qt-seg small">
          <button type="button" className={kind === "market" ? "on" : ""} onClick={() => setKind("market")}>
            Market
          </button>
          <button
            type="button"
            className={kind === "limit" ? "on" : ""}
            onClick={() => {
              setKind("limit");
              if (!limit) setLimit(String(num(passive) ?? mark ?? ""));
            }}
          >
            Limit
          </button>
        </div>
        {kind === "limit" && (
          <Stepper label="Limit price" value={limit} onChange={setLimit} step={tickN} suffix={`best ${long ? "bid" : "ask"} ${price(passive, tick)}`} />
        )}
        <Stepper
          label="Size (lots)"
          value={size}
          onChange={setSize}
          step={Math.max(1, Math.round(defaultSize / 10) || 1)}
          suffix={c ? `= $${fmt(c.perPointUsd, 3)} per point` : undefined}
        />
        <LeveragePicker
          sym={sym}
          current={num(preview?.leverage ?? quote?.leverage)}
          productMax={num(product?.max_leverage)}
          riskMax={num(quote?.risk_max_leverage)}
          onChanged={() => {
            onLeverage();
            setRecheck((n) => n + 1);
          }}
        />
        <div className="qt-two">
          <Stepper label="Stop-loss (points)" value={slPts} onChange={setSlPts} step={tickN * 10} suffix={c ? `${price(c.sl, tick)} · −$${fmt(c.riskUsd)}` : undefined} />
          <Stepper label="Take-profit (points)" value={tpPts} onChange={setTpPts} step={tickN * 10} suffix={c ? `${price(c.tp, tick)} · +$${fmt(c.rewardUsd)}` : undefined} />
        </div>
        <PlanBoxes limits={limits.data} trail={trail} partial={partial} onTrail={setTrail} onPartial={setPartial} />
        <dl className="qt-sum">
          <dt>Entry</dt>
          <dd>{kind === "market" ? `market ≈ ${price(entry, tick)}` : price(entry, tick)}</dd>
          <dt>Risk / reward</dt>
          <dd>
            <span className="neg">−${fmt(c?.riskUsd)}</span> / <span className="pos">+${fmt(c?.rewardUsd)}</span>
          </dd>
          <dt>R:R after fees</dt>
          <dd className={c && c.rrAfterFees < 1 ? "neg" : ""}>1 : {fmt(c?.rrAfterFees)}</dd>
          <dt>Margin · leverage</dt>
          <dd>
            ${fmt(preview?.margin)} · {fmt(preview?.leverage ?? quote?.leverage, 0)}x
          </dd>
          <dt>Liquidation ≈</dt>
          <dd>{price(preview?.liquidation_price_approx, tick)}</dd>
        </dl>
        <OddsLine symbol={sym} long={side === "buy"} entry={c?.entry} stop={c?.sl} target={c?.tp} rrNow={preview?.rr_now} />
        <div className="qt-sheet-foot">
        <RiskFixes
          preview={preview}
          quote={quote}
          symbol={sym}
          size={sizeN}
          onSize={(n) => setSize(String(n))}
          onChanged={() => {
            onLeverage();
            setRecheck((n) => n + 1);
          }}
        />
        {preview?.step_up_required && !preview.stepped_up && <p className="muted small">Large order: you will be asked for your code.</p>}
        <ErrorText error={a.error ?? (pv && pv.key === key ? pv.err : null)} />
        {result && <p className="qt-result">{result}</p>}
        <BadHourNotice badHour={preview?.bad_hour} ok={hourOk} onOk={setHourOk} />
        <HoldButton
          side={side}
          disabled={!body || a.busy || (preview !== null && !preview.risk.approved) || !hourCleared(preview?.bad_hour, hourOk)}
          label={`Hold to ${long ? "LONG" : "SHORT"} ${sizeN} ${sym}`}
          onConfirm={() => void place()}
        />
        <button type="button" className="qt-cancel" onClick={onClose}>
          Cancel
        </button>
        </div>
      </div>
    </div>
    </div>,
  );
}

/** Phone trade screen: price, your position, open orders, LONG / SHORT with an order sheet. */
export function QuickTrade({ cfg, symbol, onAdvanced }: { cfg: AppConfig; symbol?: string; onAdvanced: () => void }) {
  const sym = symbol ?? cfg.symbols[0] ?? "";
  const products = useQuery<Product[]>("/market/products");
  const product = products.data?.find((p) => p.symbol === sym);
  const quote = useQuery<Quote>(sym ? `/market/quote/${encodeURIComponent(sym)}` : null, { pollMs: 5000 });
  const live = useMark(sym);
  const mark = live ?? num(quote.data?.mark_price) ?? null;
  const candles = useQuery<Candle[]>(sym ? `/market/candles?symbol=${encodeURIComponent(sym)}&resolution=1m&limit=180` : null, { pollMs: 60_000 });
  const positions = useQuery<Position[]>("/positions", { topics: ["positions"], pollMs: 15_000 });
  const orders = useQuery<Order[]>("/orders/open", { topics: ["orders"], pollMs: 15_000 });
  const limits = useQuery<Record<string, unknown>>(sym ? `/risk-limits?symbol=${encodeURIComponent(sym)}` : null);
  const presets = useQuery<{ presets: Preset[] }>("/bracket-presets");
  const bot = useQuery<BotStatus>("/bot?limit=1", { pollMs: 30_000 });
  const [sheet, setSheet] = useState<"buy" | "sell" | null>(null);
  const a = useAction();
  const tick = product?.tick_size;
  const pos = positions.data?.find((p) => p.symbol === sym && Number(p.size) !== 0);
  const mine = (orders.data ?? []).filter((o) => o.symbol === sym);
  const slOrder = mine.find((o) => o.stop_order_type === "stop_loss_order");
  const tpOrder = mine.find((o) => o.stop_order_type === "take_profit_order");
  const others = mine.filter((o) => o !== slOrder && o !== tpOrder);
  const preset = presets.data?.presets.find((p) => p.symbol === sym);
  const stopPct = num(limits.data?.default_stop_pct as Dec) ?? 0.5;
  const rr = num(limits.data?.reward_risk as Dec) ?? 2;
  const slDefault = num(preset?.stop_points) ?? ((mark ?? 0) * stopPct) / 100;
  const tpDefault = num(preset?.target_points) ?? slDefault * rr;
  const defaultSize = Math.max(1, Math.floor(Number(limits.data?.default_order_size) || 0) || 1);
  const cv = num(product?.contract_value) ?? 1;
  const upnl = pos ? unrealizedPnl(pos.size, pos.entry_price, mark ?? pos.mark_price, product) : null;
  const marginN = num(pos?.margin);
  const long = pos ? Number(pos.size) > 0 : true;
  const beOk = !!pos && canBreakeven(pos.size, pos.entry_price, mark ?? pos.mark_price);
  const pts = (p: Dec | undefined) => {
    const e = num(pos?.entry_price);
    const v = num(p);
    return e !== null && v !== null ? Math.abs(v - e) : null;
  };
  const usd = (points: number | null) => (points === null || !pos ? null : points * Math.abs(Number(pos.size)) * cv);
  const close = (percent: number) =>
    a.run(async () => {
      const r = await post<{ status: string; reject_reason?: string | null; error?: string | null }>(`/positions/${encodeURIComponent(sym)}/close?wait_s=6`, { percent });
      toast(r.status === "done" ? "ok" : "error", `Close ${percent}% ${sym}: ${outcome(r)}`);
    });
  const breakeven = () =>
    a.run(async () => {
      if (!slOrder || !pos) return;
      const r = await patch<{ status: string; reject_reason?: string | null; error?: string | null }>(`/orders/${slOrder.id}`, { symbol: sym, stop_price: roundToTick(Number(pos.entry_price), tick) });
      toast(r.status === "done" ? "ok" : "error", `Stop-loss to breakeven: ${outcome(r)}`);
    });
  const cancel = (o: Order) =>
    a.run(async () => {
      const r = await del<{ status: string }>(`/orders/${o.id}?symbol=${encodeURIComponent(sym)}`);
      toast(r.status === "done" ? "ok" : "error", `Cancel order ${o.id}: ${r.status}`);
    });
  const chg = num(quote.data?.change_24h_pct);
  const sparkCandles = useMemo(() => candles.data, [candles.data]);
  return (
    <div className="qt">
      <div className="qt-pills" role="tablist" aria-label="Symbol">
        {cfg.symbols.map((s) => (
          <button key={s} type="button" role="tab" aria-selected={s === sym} className={s === sym ? "on" : ""} onClick={() => navigate(`/trade/${s}`)}>
            {s.replace(/USD$/, "")}
          </button>
        ))}
        <button type="button" className="qt-adv" onClick={onAdvanced}>
          Advanced
        </button>
      </div>
      <div className="qt-price">
        <div>
          <div className="qt-big" data-testid="mark">
            {price(mark, tick)}
          </div>
          <div className={`small ${chg === null ? "muted" : chg >= 0 ? "pos" : "neg"}`}>
            {chg === null ? "—" : `${signed(chg)} %`} 24h · <span className="nowrap">bid {price(quote.data?.best_bid, tick)}</span> · <span className="nowrap">ask {price(quote.data?.best_ask, tick)}</span>
          </div>
        </div>
        <button type="button" className="qt-chart-btn" onClick={onAdvanced} aria-label="Open the full chart">
          <Sparkline candles={sparkCandles} />
        </button>
      </div>
      <ErrorText error={quote.error ?? a.error} />

      <section className="qt-card" aria-label="Position">
        <h3>Position</h3>
        {pos ? (
          <>
            <div className="qt-pos-head">
              {bot.data?.open.some((t) => t.mode === "live" && t.symbol === sym) && <Badge kind="critical">🤖 BOT</Badge>}
              <Badge kind={long ? "ok" : "critical"}>{long ? "LONG" : "SHORT"}</Badge> <b>{fmt(Math.abs(Number(pos.size)), 0)}</b> lots @ {price(pos.entry_price, tick)}
              <span className={`qt-pnl ${upnl !== null && upnl >= 0 ? "pos" : "neg"}`}>
                {upnl === null ? "—" : `${upnl >= 0 ? "+" : "−"}$${fmt(Math.abs(upnl))}`}
                {upnl !== null && marginN ? <small> ({signed((upnl / marginN) * 100, 1)}%)</small> : null}
              </span>
            </div>
            <div className="qt-legs">
              <div>
                <span className="muted small">Stop-loss</span>
                <b>{slOrder ? price(slOrder.stop_price, tick) : <span className="warn">{orders.data ? "none" : "not loaded"}</span>}</b>
                {slOrder && <span className="small neg">{fmt(pts(slOrder.stop_price), 1)} pts · −${fmt(usd(pts(slOrder.stop_price)))}</span>}
              </div>
              <div>
                <span className="muted small">Take-profit</span>
                <b>{tpOrder ? price(tpOrder.stop_price, tick) : <span className="warn">{orders.data ? "none" : "not loaded"}</span>}</b>
                {tpOrder && <span className="small pos">{fmt(pts(tpOrder.stop_price), 1)} pts · +${fmt(usd(pts(tpOrder.stop_price)))}</span>}
              </div>
              <div>
                <span className="muted small">Liquidation</span>
                <b>{price(pos.liquidation_price, tick)}</b>
              </div>
            </div>
            <div className="qt-actions">
              <button
                type="button"
                onClick={() => void close(50)}
                disabled={a.busy || Math.abs(Number(pos.size)) < 2}
                title={Math.abs(Number(pos.size)) < 2 ? "1 contract can't be halved: use Close" : "Close half the position"}
              >
                Close 50%
              </button>
              <button type="button" className="danger" onClick={() => void close(100)} disabled={a.busy}>
                Close
              </button>
              <button
                type="button"
                onClick={() => void breakeven()}
                disabled={a.busy || !slOrder || !beOk}
                title={beOk ? "Move the stop-loss to your entry price" : `Possible once price is ${long ? "above" : "below"} your entry`}
              >
                SL → breakeven
              </button>
            </div>
          </>
        ) : (
          <NoRows q={positions} what="your position">
            No {sym} position.
          </NoRows>
        )}
      </section>

      <section className="qt-card" aria-label="Open orders">
        <h3>Open orders {others.length ? `(${others.length})` : ""}</h3>
        {others.length ? (
          <ul className="qt-orders">
            {others.map((o) => (
              <li key={o.id}>
                <span className={o.side === "buy" ? "pos" : "neg"}>{o.side === "buy" ? "BUY" : "SELL"}</span> {fmt(o.unfilled_size, 0)} @{" "}
                {price(o.limit_price ?? o.stop_price, tick)}
                <span className="muted small"> {o.order_type.replace("_order", "")}</span>
                <button type="button" className="small" onClick={() => void cancel(o)} disabled={a.busy}>
                  Cancel
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <NoRows q={orders} what="your open orders">
            None.
          </NoRows>
        )}
      </section>

      <div className="qt-bar">
        <button type="button" className="buy" onClick={() => setSheet("buy")} disabled={!mark}>
          LONG
        </button>
        <button type="button" className="sell" onClick={() => setSheet("sell")} disabled={!mark}>
          SHORT
        </button>
      </div>
      {sheet && (
        <OrderSheet
          side={sheet}
          sym={sym}
          product={product}
          quote={quote.data}
          mark={mark}
          defaultSize={defaultSize}
          slDefault={slDefault}
          tpDefault={tpDefault}
          onClose={() => setSheet(null)}
          onLeverage={() => quote.reload()}
        />
      )}
    </div>
  );
}
