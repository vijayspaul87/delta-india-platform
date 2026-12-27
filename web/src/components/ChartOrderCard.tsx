import { useEffect, useState, type ReactNode } from "react";
import {
  del,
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
import { canBreakeven, roundToTick, unrealizedPnl, wholeLots } from "../calc";
import { fmt, num, outcome, price, signedUsd } from "../format";
import { useAction, useMark, useQuery } from "../hooks";
import { BASE } from "../router";
import { OrderSheet } from "../pages/QuickTrade";
import { OddsBothLine } from "./OddsLine";
import { ErrorText, toast } from "./ui";
import {
  dailyLoss,
  freshSignal,
  levelIdeas,
  lotsForRisk,
  nearestLevels,
  type Level,
} from "../levels";
import type { ObSignals } from "../obSignals";
import { smcRecordLine, smcWhy, type SmcData } from "../smc";

export interface PriceAlert {
  id: number;
  symbol: string;
  price: Dec;
  note: string;
  active: boolean;
  triggered_at: string | null;
  triggered_price: Dec | null;
}

const MODE_KEY = "ta.co.sizeMode";
const RISK_KEY = "ta.co.riskUsd";
const store = {
  get: (k: string) => {
    try {
      return localStorage.getItem(k);
    } catch {
      return null;
    }
  },
  set: (k: string, v: string) => {
    try {
      localStorage.setItem(k, v);
    } catch {
      /* private mode */
    }
  },
};

// one section of the trading band: a heading that folds the section sideways to a one-line live
// summary (remembered per section), so the band only takes room for what's in use
function Sec(props: {
  id: string;
  title: string;
  className: string;
  testId?: string;
  defaultOpen: boolean;
  summary: ReactNode;
  children: ReactNode;
}) {
  const key = `ta.co.sec.${props.id}`;
  const [open, setOpen] = useState(() => {
    const v = store.get(key);
    return v === null ? props.defaultOpen : v === "1";
  });
  const toggle = () => {
    setOpen(!open);
    store.set(key, open ? "0" : "1");
  };
  return (
    <div
      className={`${props.className} co-sec ${open ? "open" : "shut"}`}
      data-testid={props.testId}
      // folded, the whole tile opens it (its own buttons keep their job)
      onClick={(e) => {
        if (!open && !(e.target as HTMLElement).closest("button, a")) toggle();
      }}
    >
      <button
        type="button"
        className="co-h co-sec-h"
        aria-expanded={open}
        aria-label={`${open ? "Fold" : "Open"} ${props.title}`}
        title={open ? "Fold to one line" : "Open this section"}
        onClick={toggle}
      >
        {props.title} <span className="co-sec-caret">{open ? "◂" : "▸"}</span>
      </button>
      {open ? (
        props.children
      ) : (
        <div className="co-sec-sum">{props.summary}</div>
      )}
    </div>
  );
}

/** "+$12.30" / "−$4.10" / "—". */
export const usd = signedUsd;
const cls = (v: number | null | undefined) =>
  v === null || v === undefined || Math.abs(v) < 0.005
    ? "muted"
    : v > 0
      ? "pos"
      : "neg";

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
        <span className="muted">Total</span>{" "}
        <b className={cls(total)}>{usd(total)}</b>
      </span>
    </span>
  );
}

/** The full-screen chart's top line, under the price (screens without the order card: phones):
 * the open position's live PnL on this symbol ("+$38.20", at the live mark, before fees; side,
 * size and entry on hover), or when flat today's realized PnL ("today +$12,117": whole dollars
 * from $1,000, so it fits a phone). Green in
 * profit, red in loss; nothing when flat with nothing realized today. */
/** "+$12,117" / "−$1,234": whole dollars. */
const wholeUsd = (v: number) =>
  `${v < 0 ? "−" : "+"}$${Math.round(Math.abs(v)).toLocaleString("en-US")}`;

export function PositionPnl({ sym, product }: { sym: string; product?: Product }) {
  const mark = useMark(sym);
  const positions = useQuery<Position[]>("/positions", {
    topics: ["positions"],
    pollMs: 15_000,
  });
  const day = useQuery<Pnl>("/pnl?period=day", {
    topics: ["fills", "positions"],
    pollMs: 30_000,
  });
  const pos = positions.data?.find((x) => x.symbol === sym && (num(x.size) ?? 0) !== 0);
  if (!pos) {
    const realized = num(day.data?.realized_pnl_gross);
    if (realized === null || Math.abs(realized) < 0.005) return null;
    return (
      <span
        className={`full-pos ${cls(realized)}`}
        data-testid="full-pos"
        title="Realized today (all symbols, before fees)"
      >
        today {Math.abs(realized) >= 1000 ? wholeUsd(realized) : usd(realized)}
      </span>
    );
  }
  const size = num(pos.size) ?? 0;
  const v = unrealizedPnl(pos.size, pos.entry_price, mark ?? pos.mark_price, product);
  return (
    <span
      className={`full-pos ${cls(v)}`}
      data-testid="full-pos"
      title={`Open ${size > 0 ? "long" : "short"} ${Math.abs(size)} from ${String(pos.entry_price)}: live PnL (before fees)`}
    >
      {usd(v)}
    </span>
  );
}

/**
 * The full-screen chart's order card (top right): the open position with its
 * live PnL, stop-loss / take-profit and Close buttons, and LONG / SHORT. LONG / SHORT open the
 * Quick Trade order sheet (preview, Risk's refusal fixes, hold to confirm); every order goes
 * through Risk -> Execution with its stop-loss and take-profit attached.
 */
export function ChartOrderCard({
  sym,
  product,
  levels = [],
  openKey,
  startOpen = true,
  symbols,
  onSymbol,
  smc,
}: {
  sym: string;
  product?: Product;
  levels?: Level[];
  /** remembers open / collapsed under this key; without it the band can't collapse */
  openKey?: string;
  startOpen?: boolean;
  /** the multi-chart's symbols: a picker in the band when there are several */
  symbols?: string[];
  onSymbol?: (s: string) => void;
  /** the chart's SMC layer (when it is on): its newest signal shows here with Use */
  smc?: SmcData;
}) {
  const [open, setOpenState] = useState(() => {
    if (!openKey) return true;
    const v = store.get(openKey);
    return v === null ? startOpen : v === "1";
  });
  const setOpen = (on: boolean) => {
    setOpenState(on);
    if (openKey) store.set(openKey, on ? "1" : "0");
  };
  const quote = useQuery<Quote>(`/market/quote/${encodeURIComponent(sym)}`, {
    pollMs: 5000,
  });
  const mark = useMark(sym) ?? num(quote.data?.mark_price);
  const positions = useQuery<Position[]>("/positions", {
    topics: ["positions"],
    pollMs: 15_000,
  });
  const orders = useQuery<Order[]>("/orders/open", {
    topics: ["orders"],
    pollMs: 15_000,
  });
  const limits = useQuery<Record<string, unknown>>(
    `/risk-limits?symbol=${encodeURIComponent(sym)}`,
  );
  const presets = useQuery<{ presets: Preset[] }>("/bracket-presets");
  const [sheet, setSheet] = useState<"buy" | "sell" | null>(null);
  const [size, setSize] = useState<string | null>(null);
  const [mode, setModeState] = useState<"lots" | "risk">(() =>
    store.get(MODE_KEY) === "risk" ? "risk" : "lots",
  );
  const setMode = (m: "lots" | "risk") => {
    setModeState(m);
    store.set(MODE_KEY, m);
  };
  const [risk, setRiskState] = useState(() => store.get(RISK_KEY) ?? "10");
  const setRisk = (v: string) => {
    setRiskState(v);
    store.set(RISK_KEY, v);
  };
  // stop-loss / take-profit distances picked from the levels list (points from the mark)
  const [slSet, setSlSet] = useState<number | null>(null);
  const [tpSet, setTpSet] = useState<number | null>(null);
  const [alertPx, setAlertPx] = useState("");
  // keyboard: B opens a LONG, S a SHORT, Esc closes the sheet (not while typing)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      if (
        t &&
        (t.tagName === "INPUT" ||
          t.tagName === "TEXTAREA" ||
          t.tagName === "SELECT")
      )
        return;
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.key === "Escape") setSheet(null);
      else if (e.key === "b" || e.key === "B") setSheet((x) => x ?? "buy");
      else if (e.key === "s" || e.key === "S") setSheet((x) => x ?? "sell");
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  const day = useQuery<Pnl>("/pnl?period=day", {
    topics: ["fills", "positions"],
    pollMs: 30_000,
  });
  const alerts = useQuery<PriceAlert[]>(
    `/price-alerts?symbol=${encodeURIComponent(sym)}`,
    {
      pollMs: 15_000,
    },
  );
  const a = useAction(); // orders: close, breakeven
  // debate and price alerts on their own: a slow one must never grey out Close
  const aux = useAction();
  // shown as a toast too: the error line sits in a section that can be folded
  const failed = a.error ?? aux.error;
  useEffect(() => {
    if (failed) toast("error", failed);
  }, [failed]);
  const tick = product?.tick_size;
  const cv = num(product?.contract_value) ?? 1;

  const pos = positions.data?.find(
    (p) => p.symbol === sym && Number(p.size) !== 0,
  );
  const mine = (orders.data ?? []).filter((o) => o.symbol === sym);
  const slOrder = mine.find((o) => o.stop_order_type === "stop_loss_order");
  const tpOrder = mine.find((o) => o.stop_order_type === "take_profit_order");
  const upnl = pos
    ? unrealizedPnl(pos.size, pos.entry_price, mark ?? pos.mark_price, product)
    : null;
  const marginN = num(pos?.margin);
  const long = pos ? Number(pos.size) > 0 : true;
  const beOk =
    !!pos && canBreakeven(pos.size, pos.entry_price, mark ?? pos.mark_price);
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
  const slBase = num(preset?.stop_points) ?? ((mark ?? 0) * stopPct) / 100;
  const slPts = slSet ?? slBase;
  const tpPts = tpSet ?? num(preset?.target_points) ?? slPts * rr;
  const defaultSize = Math.max(
    1,
    Math.floor(Number(limits.data?.default_order_size) || 0) || 1,
  );
  const riskN = Number(risk) || 0;
  const sizeN =
    mode === "risk"
      ? lotsForRisk(riskN, slPts, cv)
      : Math.max(1, wholeLots(size ?? defaultSize) || 1);
  const loss = dailyLoss(
    num(day.data?.equity_start),
    num(day.data?.equity_now),
    num(limits.data?.max_daily_loss as Dec),
    num(limits.data?.daily_loss_pct as Dec),
  );
  const near = mark
    ? nearestLevels(levels, mark, 3, Math.max(num(tick) ?? 0, mark * 0.0002))
    : { above: [], below: [] };
  const myAlerts = (alerts.data ?? []).filter((x) => x.symbol === sym);
  // ideas: long / short from the nearest levels, and the newest OB-zone signal (7m candles)
  const ob = useQuery<ObSignals>(
    `/market/ob-signals?symbol=${encodeURIComponent(sym)}&minutes=7&days=1`,
    { pollMs: 60_000 },
  );
  const ideas = mark ? levelIdeas(near.above, near.below, mark) : [];
  const bestRR = Math.max(0, ...ideas.map((x) => x.rr));
  const trend = ob.data?.trend ?? "none";
  // age counted to the newest candle (ages refresh with each poll)
  const lastBar = ob.data?.last_bar;
  const sig =
    mark && ob.data && lastBar
      ? freshSignal(ob.data.signals, mark, lastBar)
      : null;
  // the SMC layer's newest signal: fresh for 2 h or four of its bars, whichever is longer
  const smcSig =
    mark && smc?.last_bar && smc.symbol === sym
      ? freshSignal(
          smc.signals,
          mark,
          smc.last_bar,
          Math.max(2 * 3600, 4 * smc.minutes * 60),
        )
      : null;
  // bull vs bear on one idea: Jarvis argues both sides and gives a verdict (it places nothing)
  const debate = (
    side: "buy" | "sell",
    entry: number,
    stop: number,
    target: number,
    source: string,
  ) =>
    aux.run(async () => {
      await post("/jarvis/debate", {
        symbol: sym,
        side,
        entry: roundToTick(entry, tick),
        stop: roundToTick(stop, tick),
        target: roundToTick(target, tick),
        source,
      });
      toast(
        "ok",
        "Jarvis is debating it, bull vs bear: the verdict appears on the Jarvis screen in a minute.",
        8000,
      );
    });
  const debateBtn = (
    side: "buy" | "sell",
    entry: number,
    stop: number,
    target: number,
    source: string,
  ) => (
    <button
      type="button"
      className="small-btn"
      aria-label={`Debate the ${source}`}
      title="Ask Jarvis to argue the bull case and the bear case, then give a verdict (advice only; it places nothing)"
      disabled={aux.busy}
      onClick={() => void debate(side, entry, stop, target, source)}
    >
      Debate
    </button>
  );
  const applyIdea = (side: "buy" | "sell", sl: number, tp: number) => {
    setSlSet(sl);
    setTpSet(tp);
    setSheet(side);
  };
  const smcRec = smcRecordLine(smc?.record);
  const trendTag =
    trend !== "none" ? (
      <span className={`co-trend ${trend === "up" ? "pos" : "neg"}`}>
        4h {trend === "up" ? "↑ up" : "↓ down"}
      </span>
    ) : null;
  // the live OB / SMC signal rows: shown even when the Ideas section is folded
  const sigRows =
    sig || (smcSig && smc) ? (
      <>
        {sig && (
          <div className={`co-idea sig ${sig.live ? "" : "stale"}`}>
            <span className={sig.sig.side === "buy" ? "pos" : "neg"}>
              ★ {sig.sig.side === "buy" ? "Buy" : "Sell"}{" "}
              {sig.sig.status === "frvp" ? "at FRVP POC" : "signal"}
            </span>
            <span className="muted small">
              {sig.ageS < 60 ? "now" : `${Math.round(sig.ageS / 60)}m ago`} @{" "}
              {price(String(sig.sig.entry), tick)}
            </span>
            {sig.live ? (
              <button
                type="button"
                className="small-btn"
                title={`SL ${price(String(sig.sig.stop), tick)} · TP (2R) ${price(String(sig.sig.target_2r), tick)}`}
                onClick={() => applyIdea(sig.sig.side, sig.slPts, sig.tpPts)}
              >
                Use
              </button>
            ) : (
              <span className="muted small">price moved past it</span>
            )}
            {sig.live &&
              mark &&
              debateBtn(
                sig.sig.side,
                mark,
                sig.sig.stop,
                sig.sig.target_2r,
                "OB signal",
              )}
          </div>
        )}
        {smcSig && smc && (
          <div
            className={`co-idea sig ${smcSig.live ? "" : "stale"}`}
            data-testid="co-smc"
          >
            <span
              className={smcSig.sig.side === "buy" ? "pos" : "neg"}
              title={smcWhy(smcSig.sig)}
            >
              {smcSig.sig.side === "buy" ? "▲ SMC Buy" : "▼ SMC Sell"}{" "}
              {smcSig.sig.score}/{smcSig.sig.max}
            </span>
            <span className="muted small" title={smcWhy(smcSig.sig)}>
              {smc.minutes}m ·{" "}
              {smcSig.ageS < 60
                ? "now"
                : `${Math.round(smcSig.ageS / 60)}m ago`}{" "}
              @ {price(String(smcSig.sig.entry), tick)}
            </span>
            {smcSig.live && mark ? (
              <>
                <button
                  type="button"
                  className="small-btn"
                  aria-label="Use the SMC signal"
                  title={`Open the order sheet with SL ${price(String(smcSig.sig.stop), tick)} · TP (2R) ${price(String(smcSig.sig.target_2r), tick)} (you still confirm)`}
                  onClick={() =>
                    applyIdea(smcSig.sig.side, smcSig.slPts, smcSig.tpPts)
                  }
                >
                  Use
                </button>
                {debateBtn(
                  smcSig.sig.side,
                  mark,
                  smcSig.sig.stop,
                  smcSig.sig.target_2r,
                  `SMC signal ${smc.minutes}m`,
                )}
              </>
            ) : (
              <span className="muted small">price moved past it</span>
            )}
          </div>
        )}
        {smcSig && smcRec && (
          <div
            className={`co-smc-rec small ${smcRec.tone}`}
            data-testid="co-smc-record"
            title="How these signals did: the newest backtest-lab run (2R, fees in) and their paper trades. Judge before you use them."
          >
            {smcRec.text}
          </div>
        )}
      </>
    ) : null;
  const addAlert = (px: number, note = "") =>
    aux.run(async () => {
      const v = roundToTick(px, tick);
      await post("/price-alerts", { symbol: sym, price: v, note });
      toast("ok", `Alert set: ${sym} at ${price(v, tick)}`);
      setAlertPx("");
      alerts.reload();
    });
  const dropAlert = (id: number) =>
    aux.run(async () => {
      await del(`/price-alerts/${id}`);
      alerts.reload();
    });
  const levelRow = (l: Level) => {
    const d = mark ? Math.abs(l.price - mark) : 0;
    return (
      <li key={`${l.label}-${l.price}`} className={`co-lvl k-${l.kind}`}>
        <span className="co-lvl-name" title={l.label}>
          {l.label}
        </span>
        <b className="co-lvl-px">{price(String(l.price), tick)}</b>
        <span
          className="muted co-lvl-d"
          title={`${fmt(d, 0)} points away: $${fmt(d * sizeN * cv)} at ${fmt(sizeN, 0)} lots`}
        >
          {fmt(d, 0)}
          <span className="co-pts"> pts</span>
        </span>
        <span className="co-lvl-act">
          <button
            type="button"
            aria-label={`Stop-loss at ${l.label}`}
            title="Use as the stop-loss (distance from price)"
            onClick={() => setSlSet(d)}
          >
            SL
          </button>
          <button
            type="button"
            aria-label={`Take-profit at ${l.label}`}
            title="Use as the take-profit (distance from price)"
            onClick={() => setTpSet(d)}
          >
            TP
          </button>
          <button
            type="button"
            aria-label={`Alert at ${l.label}`}
            title="Alert me when price crosses it"
            onClick={() => void addAlert(l.price, l.label)}
          >
            🔔
          </button>
        </span>
      </li>
    );
  };
  const step = Math.max(1, Math.round(defaultSize / 10) || 1);

  const close = (percent: number) =>
    a.run(async () => {
      const r = await post<{
        status: string;
        reject_reason?: string | null;
        error?: string | null;
      }>(`/positions/${encodeURIComponent(sym)}/close?wait_s=6`, { percent });
      toast(
        r.status === "done" ? "ok" : "error",
        `Close ${percent}% ${sym}: ${outcome(r)}`,
      );
    });
  const breakeven = () =>
    a.run(async () => {
      if (!slOrder || !pos) return;
      const r = await patch<{
        status: string;
        reject_reason?: string | null;
        error?: string | null;
      }>(`/orders/${slOrder.id}`, {
        symbol: sym,
        stop_price: roundToTick(Number(pos.entry_price), tick),
      });
      toast(
        r.status === "done" ? "ok" : "error",
        `Stop-loss to breakeven: ${outcome(r)}`,
      );
    });

  const realizedToday = num(day.data?.realized_pnl_gross);
  const picker =
    symbols && new Set(symbols).size > 1 ? (
      <select
        aria-label="Trading panel symbol"
        value={sym}
        onClick={(e) => e.stopPropagation()}
        onChange={(e) => onSymbol?.(e.target.value)}
      >
        {[...new Set(symbols)].map((x) => (
          <option key={x}>{x}</option>
        ))}
      </select>
    ) : null;
  const sheetEl = sheet && (
    <OrderSheet
      aside={openKey === "ta.co.open.full"}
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
  );
  if (!open)
    return (
      <aside
        className="chart-order collapsed"
        aria-label="Order card"
        data-testid="chart-order"
      >
        {picker}
        <button
          type="button"
          className="co-summary"
          aria-label="Show trading panel"
          aria-expanded={false}
          onClick={() => setOpen(true)}
        >
          {!picker && <b>{sym}</b>}
          <b className="co-sum-px">{mark ? price(String(mark), tick) : "—"}</b>
          {pos ? (
            <span>
              <span className={`co-side ${long ? "buy" : "sell"}`}>
                {long ? "LONG" : "SHORT"}
              </span>{" "}
              {fmt(lots, 0)} @ {price(pos.entry_price, tick)}{" "}
              <b className={cls(upnl)}>{usd(upnl)}</b>
            </span>
          ) : (
            positions.data ? (
              <span className="muted">No position</span>
            ) : (
              <span className="warn">
                {positions.error ? "Position not loaded" : "Loading…"}
              </span>
            )
          )}
          <span>
            <span className="muted">Realized today</span>{" "}
            <b className={cls(realizedToday)}>{usd(realizedToday)}</b>
          </span>
          {loss && (
            <span className={loss.close ? "warn" : "muted"}>
              Loss left ${fmt(loss.left)}
            </span>
          )}
          <span className="co-sum-open">
            ▾<span className="co-sum-word"> Trade</span>
          </span>
        </button>
        {/* phones: Short / Long right in the docked line, as on the exchange's app */}
        <div className="co-quick">
          <button
            type="button"
            className="co-sell"
            disabled={!mark}
            onClick={() => setSheet("sell")}
          >
            Short
          </button>
          <button
            type="button"
            className="co-buy"
            disabled={!mark}
            onClick={() => setSheet("buy")}
          >
            Long
          </button>
        </div>
        {sheetEl}
      </aside>
    );
  return (
    <aside
      className="chart-order"
      aria-label="Order card"
      data-testid="chart-order"
    >
      {(picker || openKey) && (
        <div className="co-tools">
          {picker}
          {openKey && (
            <button
              type="button"
              className="small-btn"
              aria-label="Collapse trading panel"
              aria-expanded={true}
              title="Collapse to one line"
              onClick={() => setOpen(false)}
            >
              ▴
            </button>
          )}
        </div>
      )}
      {pos ? (
        <Sec
          id="pos"
          title="Position"
          className="co-pos"
          testId="co-position"
          defaultOpen={true}
          summary={
            <>
              <span className={`co-side ${long ? "buy" : "sell"}`}>
                {long ? "LONG" : "SHORT"}
              </span>{" "}
              <b>{fmt(lots, 0)}</b>{" "}
              <span className={`co-upnl-sum ${cls(upnl)}`}>{usd(upnl)}</span>
              {orders.data && !slOrder && <b className="warn"> no SL</b>}
            </>
          }
        >
          <div className="co-pos-grid">
            <div className="co-pos-head">
              <span className={`co-side ${long ? "buy" : "sell"}`}>
                {long ? "LONG" : "SHORT"}
              </span>
              <b>{fmt(lots, 0)}</b>
              <span className="muted">@</span> {price(pos.entry_price, tick)}
            </div>
            <div className="co-leg">
              <span className="muted">SL</span>
              {slOrder ? (
                <>
                  <span>{price(slOrder.stop_price, tick)}</span>
                  <span className={cls(legUsd(slOrder.stop_price))}>
                    {usd(legUsd(slOrder.stop_price))}
                  </span>
                </>
              ) : (
                <b className="warn">{orders.data ? "none" : "not loaded"}</b>
              )}
            </div>
            <div
              className={`co-upnl ${cls(upnl)}`}
              title="Unrealised PnL (and % of the margin)"
            >
              {usd(upnl)}
              {upnl !== null && marginN ? (
                <small> {fmt((upnl / marginN) * 100, 1)}%</small>
              ) : null}
            </div>
            <div className="co-leg">
              <span className="muted">TP</span>
              {tpOrder ? (
                <>
                  <span>{price(tpOrder.stop_price, tick)}</span>
                  <span className={cls(legUsd(tpOrder.stop_price))}>
                    {usd(legUsd(tpOrder.stop_price))}
                  </span>
                </>
              ) : (
                <b className="warn">{orders.data ? "none" : "not loaded"}</b>
              )}
            </div>
          </div>
          <div className="co-actions">
            <button
              type="button"
              className="small-btn"
              onClick={() => void close(50)}
              disabled={a.busy || lots < 2}
              title={
                lots < 2
                  ? "1 contract can't be halved: use Close"
                  : "Close half the position"
              }
            >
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
        </Sec>
      ) : (
        <div className="co-none">
          <div className="co-h">Position</div>
          {positions.data ? (
            <p className="muted small">No {sym} position.</p>
          ) : positions.error ? (
            <p className="warn small" role="alert">
              Couldn't load your position.{" "}
              <button type="button" className="link" onClick={positions.reload}>
                Try again
              </button>
            </p>
          ) : (
            <p className="muted small">Loading…</p>
          )}
        </div>
      )}

      <Sec
        id="new"
        title="New order"
        className="co-new"
        defaultOpen={true}
        summary={
          <span className="co-buttons">
            <button
              type="button"
              className="co-buy"
              disabled={!mark}
              title="Keyboard: B"
              onClick={() => setSheet("buy")}
            >
              LONG
            </button>
            <button
              type="button"
              className="co-sell"
              disabled={!mark}
              title="Keyboard: S"
              onClick={() => setSheet("sell")}
            >
              SHORT
            </button>
          </span>
        }
      >
        <div className="co-mode" role="group" aria-label="Size by">
          <button
            type="button"
            aria-pressed={mode === "lots"}
            onClick={() => setMode("lots")}
          >
            Lots
          </button>
          <button
            type="button"
            aria-pressed={mode === "risk"}
            onClick={() => setMode("risk")}
          >
            Risk $
          </button>
        </div>
        {mode === "lots" ? (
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
            <button
              type="button"
              aria-label="Size plus"
              onClick={() => setSize(String(sizeN + step))}
            >
              +
            </button>
          </span>
        ) : (
          <span className="co-size">
            <span className="muted small">Risk $</span>
            <input
              inputMode="decimal"
              aria-label="Risk in dollars"
              value={risk}
              onChange={(e) => setRisk(e.target.value)}
            />
            <span className="small" data-testid="co-risk-lots">
              = <b>{fmt(sizeN, 0)}</b> lots
            </span>
          </span>
        )}
        <span className="muted small co-brk">
          SL {fmt(slPts, 0)}
          {slSet !== null && (
            <button
              type="button"
              className="link"
              aria-label="Reset stop-loss"
              onClick={() => setSlSet(null)}
            >
              ↺
            </button>
          )}{" "}
          / TP {fmt(tpPts, 0)}
          {tpSet !== null && (
            <button
              type="button"
              className="link"
              aria-label="Reset take-profit"
              onClick={() => setTpSet(null)}
            >
              ↺
            </button>
          )}{" "}
          pts · <span className="neg">−${fmt(slPts * sizeN * cv)}</span> /{" "}
          <span className="pos">+${fmt(tpPts * sizeN * cv)}</span>
        </span>
        <OddsBothLine symbol={sym} mark={mark} slPts={slPts} tpPts={tpPts} />
        <div className="co-buttons">
          <button
            type="button"
            className="co-buy"
            disabled={!mark}
            title="Keyboard: B"
            onClick={() => setSheet("buy")}
          >
            LONG
          </button>
          <button
            type="button"
            className="co-sell"
            disabled={!mark}
            title="Keyboard: S"
            onClick={() => setSheet("sell")}
          >
            SHORT
          </button>
        </div>
        <ErrorText error={a.error} />
      </Sec>

      <Sec
        id="day"
        title="Daily loss limit"
        className={`co-day small${loss?.close ? " close" : ""}`}
        testId="co-day"
        defaultOpen={false}
        summary={
          loss ? (
            <span
              title={`Lost today ${usd(-loss.used)} of the ${usd(loss.cap).replace("+", "")} limit`}
            >
              <b>${fmt(loss.left)}</b> <span className="muted">left</span>
              <span className="co-bar" aria-hidden="true">
                <span
                  style={{
                    width: `${Math.min(100, (loss.used / loss.cap) * 100)}%`,
                  }}
                />
              </span>
            </span>
          ) : (
            <span className="muted">none set</span>
          )
        }
      >
        <div>
          <a
            href={`${BASE}/risk`}
            target="_blank"
            rel="noopener"
            className="co-h-link"
            title="Set on the Risk page (Daily loss limit: max daily loss $ or % of equity). When today's loss reaches it, Risk refuses new orders that add risk until the next UTC day."
          >
            set on Risk ↗
          </a>
        </div>
        {loss ? (
          <div
            title={`Lost today ${usd(-loss.used)} of the ${usd(loss.cap).replace("+", "")} limit`}
          >
            <b data-testid="co-loss-left">${fmt(loss.left)}</b>{" "}
            <span className="muted">left of ${fmt(loss.cap)}</span>
            <div className="co-bar" aria-hidden="true">
              <span
                style={{
                  width: `${Math.min(100, (loss.used / loss.cap) * 100)}%`,
                }}
              />
            </div>
          </div>
        ) : (
          <div className="muted">No limit set.</div>
        )}
        <div
          className="muted"
          title="Positions closed today (UTC): a count, not a limit"
        >
          Closed today{" "}
          <b className="co-plain">{day.data?.closed_positions ?? "—"}</b>
          {day.data
            ? ` · ${day.data.wins} won, ${day.data.closed_positions - day.data.wins} lost`
            : ""}
        </div>
      </Sec>

      <Sec
        id="levels"
        title="Nearest levels"
        className="co-levels"
        testId="co-levels"
        defaultOpen={false}
        summary={
          <>
            {near.above[0] && mark ? (
              <span
                className="pos"
                title={`${near.above[0].label} ${price(String(near.above[0].price), tick)}`}
              >
                ↑ {fmt(near.above[0].price - mark, 0)}
              </span>
            ) : null}{" "}
            {near.below[0] && mark ? (
              <span
                className="neg"
                title={`${near.below[0].label} ${price(String(near.below[0].price), tick)}`}
              >
                ↓ {fmt(mark - near.below[0].price, 0)}
              </span>
            ) : null}
            {near.above.length + near.below.length === 0 && (
              <span className="muted">none</span>
            )}
            {myAlerts.some((x) => x.active) && (
              <span className="muted" title="Active price alerts">
                {" "}
                🔔{myAlerts.filter((x) => x.active).length}
              </span>
            )}
          </>
        }
      >
        {near.above.length + near.below.length === 0 ? (
          <p className="muted small">
            Turn on FRVP, zones or the value area to list levels.
          </p>
        ) : (
          <div className="co-lvl-cols">
            <div>
              <div
                className="co-dir pos"
                title="Levels above the price: resistance. Where a long could take profit, or a short put its stop. The number is the distance in points."
              >
                ↑ Above · resistance
              </div>
              <ul className="co-lvls" aria-label="Levels above the price">
                {near.above.length ? (
                  near.above.map(levelRow)
                ) : (
                  <li className="muted small">none</li>
                )}
              </ul>
            </div>
            <div>
              <div
                className="co-dir neg"
                title="Levels below the price: support. Where a short could take profit, or a long put its stop. The number is the distance in points."
              >
                ↓ Below · support
              </div>
              <ul className="co-lvls" aria-label="Levels below the price">
                {near.below.length ? (
                  near.below.map(levelRow)
                ) : (
                  <li className="muted small">none</li>
                )}
              </ul>
            </div>
          </div>
        )}
        <div className="co-alert-row" data-testid="co-alerts">
          <span
            className="co-alert-ico"
            title="Price alerts: a push and Mattermost message when price crosses. 🔔 on a level sets one there."
          >
            🔔
          </span>
          {myAlerts.slice(0, 6).map((x) => (
            <span
              key={x.id}
              className={`co-alert-chip ${x.active ? "" : "muted"}`}
              title={x.note || undefined}
            >
              {x.active ? "" : "✓ "}
              {price(x.price, tick)}
              {x.active ? (
                <button
                  type="button"
                  className="link"
                  aria-label={`Delete alert ${String(x.price)}`}
                  onClick={() => void dropAlert(x.id)}
                >
                  ×
                </button>
              ) : (
                <span className="small"> hit</span>
              )}
            </span>
          ))}
          <form
            className="co-alert-add"
            onSubmit={(e) => {
              e.preventDefault();
              const v = Number(alertPx);
              if (v > 0) void addAlert(v);
            }}
          >
            <input
              inputMode="decimal"
              aria-label="Alert price"
              placeholder="alert at…"
              value={alertPx}
              onChange={(e) => setAlertPx(e.target.value)}
            />
            <button
              type="submit"
              className="small-btn"
              aria-label="Add alert"
              title="Add a price alert"
              disabled={aux.busy || !(Number(alertPx) > 0)}
            >
              +
            </button>
          </form>
        </div>
      </Sec>

      <Sec
        id="ideas"
        title="Ideas"
        className={`co-ideas ${(sig?.live ?? false) || (smcSig?.live ?? false) ? "has-sig" : ""}`}
        testId="co-ideas"
        defaultOpen={false}
        summary={
          <>
            {trendTag}
            {sigRows}
            {!sigRows && (
              <span className="muted">
                {ideas.length
                  ? `${ideas.length} from the levels · best ${fmt(bestRR, 1)}R`
                  : "none yet"}
              </span>
            )}
          </>
        }
      >
        <div
          className="co-ideas-note muted small"
          title="Built from the levels and the OB-zone signals: ideas, not advice. Use opens the order sheet with that stop-loss and take-profit; nothing is sent until you hold to confirm."
        >
          ideas, not advice {trendTag}
        </div>
        {sigRows}
        {ideas.length === 0 && !sig && !smcSig ? (
          <p className="muted small">
            Ideas show once there are levels on both sides of the price.
          </p>
        ) : (
          ideas.map((x) => {
            const withTrend =
              (x.side === "long" && trend === "up") ||
              (x.side === "short" && trend === "down");
            return (
              <div key={x.side} className="co-idea">
                <span className={x.side === "long" ? "pos" : "neg"}>
                  {x.side === "long" ? "Long" : "Short"}
                </span>
                <span
                  className="co-idea-legs small"
                  title={`Stop-loss at ${x.sl.label} ${price(String(x.sl.price), tick)} (${fmt(x.slPts, 0)} pts), take-profit at ${x.tp.label} ${price(String(x.tp.price), tick)} (${fmt(x.tpPts, 0)} pts)`}
                >
                  SL <b>{fmt(x.slPts, 0)}</b> · TP <b>{fmt(x.tpPts, 0)}</b> pts
                </span>
                <span
                  className={`co-rr ${x.rr >= 1.5 ? "good" : x.rr < 1 ? "poor" : ""}`}
                >
                  {fmt(x.rr, 1)}R
                  {x.rr === bestRR && ideas.length > 1 ? " ★" : ""}
                </span>
                {withTrend && (
                  <span
                    className="co-tag"
                    title={`The 4h trend is ${trend}: this ${x.side} goes the same way, which usually works more often than trading against it`}
                  >
                    with 4h
                  </span>
                )}
                <button
                  type="button"
                  className="small-btn"
                  aria-label={`Use the ${x.side} idea`}
                  title="Open the order sheet with this stop-loss and take-profit (you still confirm)"
                  onClick={() =>
                    applyIdea(
                      x.side === "long" ? "buy" : "sell",
                      x.slPts,
                      x.tpPts,
                    )
                  }
                >
                  Use
                </button>
                {mark &&
                  debateBtn(
                    x.side === "long" ? "buy" : "sell",
                    mark,
                    x.side === "long" ? mark - x.slPts : mark + x.slPts,
                    x.side === "long" ? mark + x.tpPts : mark - x.tpPts,
                    `${x.side} idea from the levels`,
                  )}
              </div>
            );
          })
        )}
      </Sec>

      {sheetEl}
    </aside>
  );
}
