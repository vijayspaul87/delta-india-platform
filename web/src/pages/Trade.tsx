import { useEffect, useMemo, useState } from "react";
import { QuickTrade, useIsPhone } from "./QuickTrade";
import { RiskFixes } from "../components/RiskFixes";
import { OddsLine } from "../components/OddsLine";
import { BadHourNotice, hourCleared, PlanBoxes } from "../components/PlanBoxes";
import {
  newKey,
  post,
  type AppConfig,
  type Dec,
  type IntentResult,
  type Position,
  type Preview,
  type Product,
  type Quote,
} from "../api";
import {
  KINDS,
  buildOrder,
  emptyTicket,
  hasLimit,
  isStop,
  needsSecondConfirm,
  notional,
  positionEffect,
  roundToTick,
  takeProfitForRatio,
  type Kind,
  type Ticket,
} from "../calc";
import { Badge, Card, ErrorText, Modal, Tabs, toast } from "../components/ui";
import type { Preset } from "../components/BracketPresets";
import { fmt, num, pct, price, rate } from "../format";
import { useAction, useDebounced, useMark, useQuery } from "../hooks";
import { Link, navigate } from "../router";
import { Charts } from "./Charts";
import {
  BracketLeg,
  CostSummary,
  RewardRiskRow,
  Sizing,
  type CalcInputs,
} from "../components/TicketCalc";
import { loadPrefs, savePrefs, type TicketPrefs } from "../ticketPrefs";
import { FillsTable, OrdersTable, type Filters } from "./History";
import { Orders } from "./Orders";
import { Positions } from "./Positions";

// Phone layout: one section at a time (CSS hides the others below 800 px wide).
type MobileTab = "chart" | "trade" | "book" | "positions";
const MOBILE_TABS: [MobileTab, string][] = [
  ["chart", "Chart"],
  ["trade", "Trade"],
  ["book", "Book"],
  ["positions", "Positions"],
];

const VIEW_KEY = "ta.trade.view"; // phones: "quick" (default) or "advanced"

/** Phones get Quick Trade (placing and checking orders); "Advanced" is the full screen. */
export function Trade({ cfg, symbol }: { cfg: AppConfig; symbol?: string }) {
  const phone = useIsPhone();
  const [view, setView] = useState<string>(() => {
    try {
      return localStorage.getItem(VIEW_KEY) ?? "quick";
    } catch {
      return "quick";
    }
  });
  const pick = (v: string) => {
    setView(v);
    try {
      localStorage.setItem(VIEW_KEY, v);
    } catch {
      /* ignore */
    }
  };
  if (phone && view !== "advanced")
    return <QuickTrade cfg={cfg} symbol={symbol} onAdvanced={() => pick("advanced")} />;
  return <TradeFull cfg={cfg} symbol={symbol} onQuick={phone ? () => pick("quick") : undefined} />;
}

function TradeFull({ cfg, symbol, onQuick }: { cfg: AppConfig; symbol?: string; onQuick?: () => void }) {
  const [mtab, setMtab] = useState<MobileTab>("chart");
  const products = useQuery<Product[]>("/market/products");
  const sym = symbol ?? cfg.symbols[0] ?? "";
  const product = products.data?.find((p) => p.symbol === sym);
  // the bracket (stop-loss / take-profit) starts on: see autoSl / autoTp below
  const [draft, setT] = useState<Ticket>(() => ({
    ...emptyTicket(sym),
    bracket: true,
  }));
  const t0 = useMemo(() => ({ ...draft, symbol: sym }), [draft, sym]);

  const quote = useQuery<Quote>(
    sym ? `/market/quote/${encodeURIComponent(sym)}` : null,
    { pollMs: 5000 },
  );
  const liveMark = useMark(sym);
  const mark = liveMark ?? num(quote.data?.mark_price) ?? null;
  const entryRef =
    (hasLimit(t0.kind) ? num(t0.limitPrice) : null) ??
    (isStop(t0.kind) ? num(t0.stopPrice) : null) ??
    mark;
  const calcEntry = entryRef && entryRef > 0 ? entryRef : null;
  const [prefs, setPrefsState] = useState<TicketPrefs>(loadPrefs);
  const setPrefs = (p: TicketPrefs) => {
    setPrefsState(p);
    savePrefs(p);
  };
  const lot = prefs.lot[sym] ?? 1;
  // stop-loss / take-profit defaults from the Risk page; the ratio can be changed for this
  // ticket only (the default stays on the Risk page)
  const limits = useQuery<Record<string, unknown>>(
    sym ? `/risk-limits?symbol=${encodeURIComponent(sym)}` : null,
  );
  const [rrOverride, setRrOverride] = useState<number | null>(null);
  // the size starts at the Risk page's default order size until you change it
  const [sizeTouched, setSizeTouched] = useState(false);
  const defaultSize = Math.max(0, Math.floor(Number(limits.data?.default_order_size) || 0));
  // a per-symbol preset in points (Risk page table) replaces the stop % and R:R
  const presets = useQuery<{ presets: Preset[] }>("/bracket-presets");
  const preset = presets.data?.presets.find((p) => p.symbol === sym);
  const presetStop = num(preset?.stop_points) ?? 0;
  const presetTarget = num(preset?.target_points) ?? 0;
  const rr =
    rrOverride ??
    (presetStop > 0 && presetTarget > 0 ? presetTarget / presetStop : num(limits.data?.reward_risk as Dec) || 2);
  const defaultStopPct = num(limits.data?.default_stop_pct as Dec);
  // The bracket starts on. Its stop-loss sits at the Risk page's default distance from the
  // entry (a market order's entry is the live mark) until a stop is typed by hand; the
  // take-profit follows the stop and the ratio until one is typed by hand. Reduce-only
  // (closing) orders never carry a bracket.
  const [slManual, setSlManual] = useState(false);
  const [tpManual, setTpManual] = useState(false);
  const bracketOn = t0.bracket && !t0.reduceOnly;
  const stopDist = presetStop > 0 ? presetStop : calcEntry && defaultStopPct ? (calcEntry * defaultStopPct) / 100 : 0;
  const autoSl =
    bracketOn && !slManual && calcEntry && stopDist > 0
      ? roundToTick(t0.side === "buy" ? calcEntry - stopDist : calcEntry + stopDist, product?.tick_size)
      : null;
  const stopLoss = autoSl ?? t0.stopLoss;
  const autoTp =
    prefs.autoTp &&
    !tpManual &&
    bracketOn &&
    calcEntry &&
    Number(stopLoss) > 0 &&
    Number(stopLoss) !== calcEntry
      ? roundToTick(
          presetTarget > 0 && rrOverride === null && !slManual
            ? t0.side === "buy"
              ? calcEntry + presetTarget
              : calcEntry - presetTarget
            : takeProfitForRatio(calcEntry, Number(stopLoss), rr),
          product?.tick_size,
        )
      : null;
  const t = useMemo(
    () => ({
      ...t0,
      size: !sizeTouched && defaultSize > 0 ? String(defaultSize) : t0.size,
      bracket: bracketOn,
      stopLoss,
      takeProfit: autoTp ?? t0.takeProfit,
    }),
    [t0, bracketOn, stopLoss, autoTp, sizeTouched, defaultSize],
  );
  const built = useMemo(() => buildOrder(t, mark), [t, mark]);
  const bodyKey = built.body ? JSON.stringify(built.body) : null;
  const debouncedKey = useDebounced(bodyKey, 400);
  const [recheck, setRecheck] = useState(0); // bump to re-run the preview after a fix
  const [pv, setPv] = useState<{
    key: string;
    p: Preview | null;
    err: string | null;
  } | null>(null);
  // The review is a snapshot: the automatic SL/TP follow the live price, but what you
  // confirm is exactly what was shown when you clicked Review.
  const [review, setReview] = useState<{
    body: Record<string, unknown>;
    preview: Preview | null;
    estNotional: number | null;
  } | null>(null);
  // only show the preview that matches the ticket as it is now
  const preview = pv && pv.key === bodyKey ? pv.p : null;
  const [hourOk, setHourOk] = useState(false); // "Trade anyway" in one of your losing hours
  const previewErr = pv && pv.key === bodyKey ? pv.err : null;

  useEffect(() => {
    if (!debouncedKey) return;
    let stale = false;
    post<Preview>("/orders/preview", JSON.parse(debouncedKey), {
      noStepUp: true,
    })
      .then((p) => !stale && setPv({ key: debouncedKey, p, err: null }))
      .catch(
        (e: Error) =>
          !stale && setPv({ key: debouncedKey, p: null, err: e.message }),
      );
    return () => {
      stale = true;
    };
  }, [debouncedKey, recheck]);

  const set = <K extends keyof Ticket>(k: K, v: Ticket[K]) =>
    setT((x) => ({ ...x, [k]: v }));
  const tick = product?.tick_size;
  const fillPrice = (k: "limitPrice" | "stopPrice") =>
    mark && set(k, roundToTick(mark, tick));
  const setStopLoss = (v: string) => {
    set("stopLoss", v);
    setSlManual(true);
    setTpManual(false);
  };

  const calc: CalcInputs = {
    stop: num(t.stopLoss),
    product,
    leverage: num(quote.data?.leverage),
    entry: calcEntry,
    available: num(quote.data?.available_margin),
    long: t.side === "buy",
    postOnly: t.postOnly,
  };
  const sizeN = /^\d+$/.test(t.size.trim()) ? Number(t.size) : 0;
  const pick = (p: string) => {
    if (!hasLimit(t.kind)) set("kind", "limit");
    set("limitPrice", p);
  };

  const goTicket = (side: "buy" | "sell") => {
    set("side", side);
    setMtab("trade");
    window.scrollTo({ top: 0 });
  };

  return (
    <div className="trade-screen" data-mtab={mtab}>
      <div className="ts-strip">
        <MarketStrip
          sym={sym}
          products={products.data}
          q={quote.data}
          mark={mark}
          tick={tick}
        />
      </div>
      {product && !product.streamed && (
        <p className="warn ts-note">
          No market data is recorded for {sym} (not in MD_SYMBOLS): Risk will
          reject orders without a fresh mark price.
        </p>
      )}
      <ErrorText error={quote.error} />
      {onQuick && (
        <button type="button" className="ts-quick small" onClick={onQuick}>
          ← Quick trade
        </button>
      )}
      <div className="ts-mtabs seg" role="tablist" aria-label="Trade sections">
        {MOBILE_TABS.map(([k, label]) => (
          <button
            key={k}
            type="button"
            role="tab"
            aria-selected={mtab === k}
            className={mtab === k ? "on" : ""}
            onClick={() => setMtab(k)}
          >
            {label}
          </button>
        ))}
      </div>
      <div className="ts-chart">
        <Charts
          cfg={cfg}
          symbol={sym}
          embedded
          initialRes={new URLSearchParams(window.location.search).get("res") ?? undefined}
        />
      </div>
      <div className="ts-book">
        <Card title="Order book">
          <OrderBook symbol={sym} mark={mark} tick={tick} onPick={pick} />
        </Card>
        <Card title="Recent trades">
          <RecentTrades symbol={sym} tick={tick} />
        </Card>
      </div>
      <div className="ts-ticket">
        <Card title="Order ticket">
          <form
            className="ticket"
            onSubmit={(e) => {
              e.preventDefault();
              if (built.body)
                setReview({
                  body: built.body,
                  preview,
                  estNotional: calcEntry
                    ? notional(sizeN, calcEntry, product)
                    : null,
                });
            }}
          >
            <div className="tk-col tk-setup">
              <div className="seg" role="radiogroup" aria-label="Side">
                {(["buy", "sell"] as const).map((s) => (
                  <button
                    type="button"
                    key={s}
                    role="radio"
                    aria-checked={t.side === s}
                    className={t.side === s ? `on ${s}` : ""}
                    onClick={() => set("side", s)}
                  >
                    {s === "buy" ? "Buy / Long" : "Sell / Short"}
                  </button>
                ))}
              </div>
              <LeverageControl
                symbol={sym}
                quote={quote.data}
                product={product}
                onChanged={quote.reload}
              />
              <label>
                Order type
                <select
                  name="kind"
                  value={t.kind}
                  onChange={(e) => set("kind", e.target.value as Kind)}
                >
                  {KINDS.map(([k, label]) => (
                    <option key={k} value={k}>
                      {label}
                    </option>
                  ))}
                </select>
              </label>
              {isStop(t.kind) && (
                <label>
                  Trigger price
                  <span className="with-btn">
                    <input
                      name="stop_price"
                      inputMode="decimal"
                      value={t.stopPrice}
                      onChange={(e) => set("stopPrice", e.target.value)}
                    />
                    <button
                      type="button"
                      onClick={() => fillPrice("stopPrice")}
                    >
                      Mark
                    </button>
                  </span>
                </label>
              )}
              {isStop(t.kind) && (
                <label>
                  Trigger on
                  <select
                    value={t.triggerMethod}
                    onChange={(e) =>
                      set(
                        "triggerMethod",
                        e.target.value as Ticket["triggerMethod"],
                      )
                    }
                  >
                    <option value="">exchange default</option>
                    <option value="mark_price">mark price</option>
                    <option value="last_traded_price">last traded price</option>
                  </select>
                </label>
              )}
              {hasLimit(t.kind) && (
                <label>
                  Limit price
                  <span className="with-btn">
                    <input
                      name="limit_price"
                      inputMode="decimal"
                      value={t.limitPrice}
                      onChange={(e) => set("limitPrice", e.target.value)}
                    />
                    <button
                      type="button"
                      onClick={() => fillPrice("limitPrice")}
                    >
                      Mark
                    </button>
                  </span>
                </label>
              )}
              {t.kind === "limit" && (
                <div className="row">
                  <label className="inline">
                    Time in force
                    <select
                      value={t.tif}
                      onChange={(e) =>
                        set("tif", e.target.value as Ticket["tif"])
                      }
                    >
                      <option value="gtc">GTC</option>
                      <option value="ioc">IOC</option>
                    </select>
                  </label>
                  <label className="check">
                    <input
                      type="checkbox"
                      checked={t.postOnly}
                      onChange={(e) => set("postOnly", e.target.checked)}
                    />{" "}
                    Post-only
                  </label>
                </div>
              )}
            </div>
            <div className="tk-col tk-size">
              <Sizing
                c={calc}
                size={t.size}
                onSize={(v) => {
                  setSizeTouched(true);
                  set("size", v);
                }}
                lot={lot}
                onLot={(n) =>
                  setPrefs({ ...prefs, lot: { ...prefs.lot, [sym]: n } })
                }
              />
            </div>
            <div className="tk-col tk-protect">
              <div className="row">
                <label className="check">
                  <input
                    type="checkbox"
                    checked={t.reduceOnly}
                    onChange={(e) => set("reduceOnly", e.target.checked)}
                  />{" "}
                  Reduce-only
                </label>
                <label className="check">
                  <input
                    type="checkbox"
                    checked={t.bracket}
                    disabled={t0.reduceOnly}
                    title={
                      t0.reduceOnly
                        ? "Reduce-only orders close a position: no bracket"
                        : undefined
                    }
                    onChange={(e) => {
                      set("bracket", e.target.checked);
                      setSlManual(false);
                      setTpManual(false);
                    }}
                  />{" "}
                  Bracket (TP / SL)
                </label>
              </div>
              {t.bracket && (
                <div className="bracket">
                  <BracketLeg
                    kind="tp"
                    c={calc}
                    size={sizeN}
                    value={t.takeProfit}
                    onPrice={(v) => {
                      setTpManual(true);
                      set("takeProfit", v);
                    }}
                  />
                  <BracketLeg
                    kind="sl"
                    c={calc}
                    size={sizeN}
                    value={t.stopLoss}
                    onPrice={setStopLoss}
                  />
                  <PlanBoxes
                    limits={limits.data}
                    trail={t.trail}
                    partial={t.partial}
                    onTrail={(v) => set("trail", v)}
                    onPartial={(v) => set("partial", v)}
                    disabled={!(Number(t.stopLoss) > 0)}
                  />
                  <RewardRiskRow
                    c={calc}
                    takeProfit={num(t.takeProfit)}
                    rr={rr}
                    autoTp={prefs.autoTp}
                    onPrefs={(p) => {
                      setTpManual(false);
                      if (p.rr !== rr) setRrOverride(p.rr);
                      setPrefs({ ...prefs, autoTp: p.autoTp });
                    }}
                    defaultStopPct={defaultStopPct}
                    onDefaultStop={() => {
                      // back to the automatic stop at the default distance
                      setSlManual(false);
                      setTpManual(false);
                    }}
                  />
                </div>
              )}
            </div>
            <div className="tk-col tk-confirm">
              <CostSummary c={calc} size={sizeN} />
              {built.errors.length > 0 && t.size !== "" && (
                <ul className="errors">
                  {built.errors.map((e) => (
                    <li key={e}>{e}</li>
                  ))}
                </ul>
              )}
              {built.warnings.map((w) => (
                <p key={w} className="warn">
                  {w}
                </p>
              ))}
              <BadHourNotice badHour={preview?.bad_hour} ok={hourOk} onOk={setHourOk} />
              <button
                type="submit"
                className={`primary ${t.side}`}
                disabled={!built.body || !hourCleared(preview?.bad_hour, hourOk)}
              >
                Review {t.side} order
              </button>
              <div className="tk-preview">
                <RiskFixes
                  preview={preview}
                  quote={quote.data}
                  symbol={sym}
                  onChanged={() => {
                    quote.reload();
                    setRecheck((n) => n + 1);
                  }}
                />
                {preview ? (
                  <>
                    <PreviewView p={preview} tick={tick} />
                    <OddsLine
                      symbol={sym}
                      long={t.side === "buy"}
                      entry={calcEntry}
                      stop={bracketOn ? num(t.stopLoss) : null}
                      target={bracketOn ? num(t.takeProfit) : null}
                      rrNow={preview.rr_now}
                    />
                  </>
                ) : (
                  <p className="muted small">
                    {previewErr ??
                      "Fill in the ticket to see costs and risk checks."}
                  </p>
                )}
              </div>
            </div>
          </form>
        </Card>
      </div>
      <div className="ts-bottom">
        <TradeTabs />
      </div>
      <div className="ts-mbar" aria-label="Quick order">
        <button type="button" className="buy" onClick={() => goTicket("buy")}>
          Buy / Long
        </button>
        <button type="button" className="sell" onClick={() => goTicket("sell")}>
          Sell / Short
        </button>
      </div>
      {review && (
        <ReviewDialog
          body={review.body}
          preview={review.preview}
          estNotional={review.estNotional}
          cfg={cfg}
          tick={tick}
          onClose={() => setReview(null)}
        />
      )}
    </div>
  );
}

/** Delta-style header strip: symbol, big mark price, 24h stats, funding. */
function MarketStrip({
  sym,
  products,
  q,
  mark,
  tick,
}: {
  sym: string;
  products?: Product[];
  q?: Quote;
  mark: number | null;
  tick?: string | number | null;
}) {
  const ch = num(q?.change_24h_pct);
  const dir = ch === null ? "" : ch < 0 ? "neg" : "pos";
  return (
    <div className="market-strip" data-testid="market-strip">
      <select
        aria-label="Symbol"
        className="strip-symbol"
        value={sym}
        onChange={(e) =>
          navigate(`/trade/${encodeURIComponent(e.target.value)}`)
        }
      >
        {!products?.some((p) => p.symbol === sym) && (
          <option value={sym}>{sym}</option>
        )}
        {products?.map((p) => (
          <option key={p.symbol} value={p.symbol}>
            {p.symbol}
            {p.streamed ? "" : " (no market data)"}
          </option>
        ))}
      </select>
      <span className={`strip-price ${dir}`} data-testid="mark">
        {price(mark, tick)}
      </span>
      <Stat
        label="24h change (mark)"
        value={pct(q?.change_24h_pct)}
        cls={dir}
      />
      <Stat label="Last traded" value={price(q?.last_price, tick)} wrap="desk" />
      <Stat
        label="Bid / Ask"
        value={`${price(q?.best_bid, tick)} / ${price(q?.best_ask, tick)}`}
      />
      <Stat label="24h high" value={price(q?.high_24h, tick)} />
      <Stat label="24h low" value={price(q?.low_24h, tick)} />
      <Stat label="24h vol (contracts)" value={fmt(q?.volume_24h, 0)} wrap="desk" />
      <Stat
        wrap="desk"
        label="Funding"
        value={`${rate(q?.funding_rate)}${q?.next_funding_at ? " · " + countdown(q.next_funding_at) : ""}`}
      />
    </div>
  );
}

function Stat({
  label,
  value,
  cls = "",
  wrap = "",
}: {
  label: string;
  value: string;
  cls?: string;
  wrap?: string;
}) {
  return (
    <span className={`stat ${wrap}`}>
      <span className="muted small">{label}</span>
      <span className={cls}>{value}</span>
    </span>
  );
}

/** "03h:17m" until an ISO time (or "now"). */
export function countdown(iso: string, nowMs: number = Date.now()): string {
  const s = Math.max(0, Math.floor((new Date(iso).getTime() - nowMs) / 1000));
  if (!Number.isFinite(s) || s === 0) return "now";
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  return `${String(h).padStart(2, "0")}h:${String(m).padStart(2, "0")}m`;
}

interface PublicTrade {
  ts: string;
  price: string;
  size: string;
  side: "buy" | "sell";
}

function RecentTrades({
  symbol,
  tick,
}: {
  symbol: string;
  tick?: string | number | null;
}) {
  const q = useQuery<PublicTrade[]>(
    symbol ? `/market/trades/${encodeURIComponent(symbol)}?limit=9` : null,
    { pollMs: 3000 },
  );
  if (!q.data?.length)
    return <p className="muted small">No public trades recorded yet.</p>;
  return (
    <div className="order-book" data-testid="recent-trades">
      <table>
        <thead>
          <tr>
            <th>Price</th>
            <th className="num">Size</th>
            <th className="num">Time</th>
          </tr>
        </thead>
        <tbody>
          {q.data.map((x, i) => (
            <tr key={`${x.ts}${i}`}>
              <td className={x.side === "buy" ? "pos" : "neg"}>
                {price(x.price, tick)} {x.side === "buy" ? "↗" : "↘"}
              </td>
              <td className="num">{fmt(x.size, 0)}</td>
              <td className="num muted">
                {new Date(x.ts).toLocaleTimeString([], { hour12: false })}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const LEV_PRESETS = [1, 2, 3, 5, 10, 15, 20, 25, 50, 100];

function LeverageControl({
  symbol,
  quote,
  product,
  onChanged,
}: {
  symbol: string;
  quote?: Quote;
  product?: Product;
  onChanged: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [value, setValue] = useState("");
  const riskMax = num(quote?.risk_max_leverage ?? null);
  const a = useAction();
  const submit = () =>
    a.run(async () => {
      const r = await post<IntentResult>("/leverage?wait_s=8", {
        symbol,
        leverage: value.trim(),
      });
      if (r.status === "done")
        toast("ok", `Leverage for ${symbol} set to ${value}x`);
      else if (r.status === "rejected")
        toast("error", `Leverage rejected: ${r.reject_reason}`);
      else toast("info", `Leverage change ${r.status}`);
      setOpen(false);
      onChanged();
    });
  return (
    <div className="lev">
      <button
        type="button"
        className="lev-btn"
        aria-label="Change leverage"
        onClick={() => (
          setValue(String(num(quote?.leverage) ?? "")),
          setOpen(true)
        )}
      >
        <span className="muted">Leverage</span>
        <span>
          <b data-testid="leverage">
            {quote?.leverage ? `${fmt(quote.leverage, 0)}x` : "—"}
          </b>{" "}
          <span className="muted small">({quote?.leverage_source ?? "…"})</span>{" "}
          ▾
        </span>
      </button>
      {open && (
        <Modal title={`Leverage for ${symbol}`} onClose={() => setOpen(false)}>
          <div
            className="lev-presets"
            role="group"
            aria-label="Leverage presets"
          >
            {LEV_PRESETS.filter(
              (x) => x <= (num(product?.max_leverage) ?? 100),
            ).map((x) => {
              const over = riskMax !== null && x > riskMax;
              return (
                <button
                  type="button"
                  key={x}
                  className={Number(value) === x ? "on" : ""}
                  disabled={over}
                  title={
                    over ? `Above your Risk limit (${riskMax}x)` : undefined
                  }
                  onClick={() => setValue(String(x))}
                >
                  {x}x
                </button>
              );
            })}
          </div>
          <label>
            Leverage
            <input
              autoFocus
              inputMode="decimal"
              value={value}
              onChange={(e) => setValue(e.target.value)}
            />
          </label>
          <p className="small" data-testid="lev-impact">
            {Number(value) > 0 ? (
              <>
                At {value}x a <b>{fmt(100 / Number(value), 2)}%</b> move uses up
                the margin; liquidation ≈{" "}
                <b>
                  {fmt(
                    Math.max(
                      0,
                      100 / Number(value) -
                        (num(product?.maintenance_margin_pct) ?? 0),
                    ),
                    2,
                  )}
                  %
                </b>{" "}
                from entry.
              </>
            ) : (
              "Pick a leverage."
            )}
            <br />
            <span className="muted">
              Delta allows up to {fmt(product?.max_leverage, 0)}x; your Risk
              limit is {riskMax !== null ? `${riskMax}x` : "—"} (change it on
              the Risk page).
            </span>
          </p>
          {riskMax !== null && Number(value) > riskMax && (
            <p className="error">
              {value}x is above your Risk limit of {riskMax}x: Risk will refuse
              it.
            </p>
          )}
          <p className="muted small">
            Changing leverage asks you to confirm it's you.
          </p>
          <div className="row">
            <button
              className="primary"
              disabled={a.busy || !(Number(value) > 0)}
              onClick={() => void submit()}
            >
              Set leverage
            </button>
            <button onClick={() => setOpen(false)}>Cancel</button>
          </div>
          <ErrorText error={a.error} />
        </Modal>
      )}
    </div>
  );
}

export function PreviewView({
  p,
  tick,
}: {
  p: Preview;
  tick?: string | number | null;
}) {
  return (
    <div className="preview">
      <h4>
        Risk check:{" "}
        {p.risk.approved ? (
          <Badge kind="ok">would pass</Badge>
        ) : (
          <Badge kind="critical">would be rejected</Badge>
        )}
      </h4>
      {!p.risk.approved && p.risk.reason && (
        <p className="error small">{p.risk.reason}</p>
      )}
      {p.step_up_required && (
        <p className="warn">
          Above {fmt(p.stepup_threshold, 0)} USD: you will confirm twice and{" "}
          {p.stepped_up ? "may" : "will"} be asked for a code or passkey.
        </p>
      )}
      <details className="preview-more">
        <summary>Costs and all checks</summary>
        <dl>
          <dt>Price used</dt>
          <dd>
            {price(p.price, tick)}{" "}
            <span className="muted small">({p.price_source})</span>
          </dd>
          <dt>Notional</dt>
          <dd data-testid="notional">{fmt(p.notional)} USD</dd>
          <dt>Leverage</dt>
          <dd>
            {fmt(p.leverage, 0)}x{" "}
            <span className="muted small">({p.leverage_source})</span>
          </dd>
          <dt>Est. margin</dt>
          <dd data-testid="margin">{fmt(p.margin)}</dd>
          <dt>Est. fee ({p.fee_role})</dt>
          <dd>
            {fmt(p.fee, 4)}{" "}
            <span className="muted small">@ {rate(p.fee_rate)}</span>
          </dd>
          <dt>Liq. price (approx.)</dt>
          <dd data-testid="liq">{price(p.liquidation_price_approx, tick)}</dd>
        </dl>
        <ul className="checks" data-testid="risk-checks">
          {p.risk.checks.map((c) => (
            <li key={c.check} className={c.ok ? "ok" : "fail"}>
              {c.ok ? "✓" : "✗"} {c.check.replace(/_/g, " ")}{" "}
              {c.detail && <span className="muted small">{c.detail}</span>}
            </li>
          ))}
        </ul>
        <p className="muted small">{p.note}</p>
      </details>
    </div>
  );
}

function ReviewDialog({
  body,
  preview: shown,
  estNotional,
  cfg,
  tick,
  onClose,
}: {
  body: Record<string, unknown>;
  preview: Preview | null;
  estNotional: number | null;
  cfg: AppConfig;
  tick?: string | number | null;
  onClose: () => void;
}) {
  // costs for exactly this (frozen) order
  const [fresh, setFresh] = useState<Preview | null>(null);
  useEffect(() => {
    let stale = false;
    post<Preview>("/orders/preview", body, { noStepUp: true })
      .then((p) => !stale && setFresh(p))
      .catch(() => undefined);
    return () => {
      stale = true;
    };
  }, [body]);
  const preview = fresh ?? shown;
  // One key per review: a double click or a step-up retry can never place a second order.
  const [key] = useState(newKey);
  const positions = useQuery<Position[]>("/positions", {
    topics: ["positions"],
  });
  const current =
    num(positions.data?.find((p) => p.symbol === body.symbol)?.size) ?? 0;
  const effect = positionEffect(
    current,
    body.side as "buy" | "sell",
    Number(body.size),
    Boolean(body.reduce_only),
  );
  const large =
    needsSecondConfirm(
      num(preview?.notional) ?? estNotional,
      cfg.stepup_order_notional,
    ) && !body.reduce_only;
  const [step, setStep] = useState<1 | 2>(1);
  const [result, setResult] = useState<IntentResult | null>(null);
  const a = useAction();
  const place = () =>
    a.run(async () => {
      const r = await post<IntentResult>("/orders?wait_s=8", body, {
        idempotencyKey: key,
      });
      setResult(r);
      if (r.status === "done")
        toast(
          "ok",
          `Order placed: ${String(body.side)} ${String(body.size)} ${String(body.symbol)}`,
        );
      else if (r.status === "rejected")
        toast("error", `Rejected by Risk: ${r.reject_reason}`);
      else if (r.status === "failed")
        toast("error", `Exchange refused: ${r.error}`);
    });

  const side = String(body.side);
  return (
    <Modal
      title={
        result
          ? "Order result"
          : step === 1
            ? "Review order"
            : "Confirm large order"
      }
      onClose={onClose}
    >
      {!result && (
        <>
          <p className="summary">
            <b className={side === "buy" ? "pos" : "neg"}>
              {side.toUpperCase()}
            </b>{" "}
            {String(body.size)} {String(body.symbol)}{" "}
            {String(body.kind).replace(/_/g, " ")}
            {body.limit_price
              ? ` @ ${price(body.limit_price as string, tick)}`
              : ""}
            {body.stop_price
              ? ` trigger ${price(body.stop_price as string, tick)}`
              : ""}
            {body.reduce_only ? " · reduce-only" : ""}
            {body.post_only ? " · post-only" : ""}
            {body.bracket_stop_loss_price
              ? ` · SL ${String(body.bracket_stop_loss_price)}`
              : ""}
            {body.trail ? " · trailing" : ""}
            {body.partial ? " · part profit" : ""}
            {body.bracket_take_profit_price
              ? ` · TP ${String(body.bracket_take_profit_price)}`
              : ""}
          </p>
          {preview && (
            <p>
              Notional <b>{fmt(preview.notional)} USD</b> · margin ≈{" "}
              {fmt(preview.margin)} · fee ≈ {fmt(preview.fee, 4)} · liq ≈{" "}
              {price(preview.liquidation_price_approx, tick)}
            </p>
          )}
          {positions.data && (
            <p
              className={effect.adds ? "warn" : "muted"}
              data-testid="position-effect"
              role={effect.adds ? "alert" : undefined}
            >
              {effect.adds ? "⚠ " : ""}
              {effect.text}
            </p>
          )}
          {preview && !preview.risk.approved && (
            <RiskFixes preview={preview} symbol={String(body.symbol)} onChanged={onClose} />
          )}
          {step === 2 && (
            <p className="warn" role="alert">
              This order is above {fmt(cfg.stepup_order_notional, 0)} USD
              notional. Confirm again to send it.
            </p>
          )}
          <div className="row">
            {large && step === 1 ? (
              <button className={`primary ${side}`} onClick={() => setStep(2)}>
                Continue
              </button>
            ) : (
              <button
                className={`primary ${side}`}
                onClick={() => void place()}
                disabled={a.busy}
              >
                {a.busy ? "Sending…" : `Place ${side} order`}
              </button>
            )}
            <button onClick={onClose} disabled={a.busy}>
              Cancel
            </button>
          </div>
          <ErrorText error={a.error} />
        </>
      )}
      {result && (
        <>
          <p data-testid="order-status">
            Status:{" "}
            <Badge
              kind={
                result.status === "done"
                  ? "ok"
                  : result.status === "rejected" || result.status === "failed"
                    ? "critical"
                    : "info"
              }
            >
              {result.status}
            </Badge>
            {result.replayed && (
              <span className="muted small"> (already sent: same request)</span>
            )}
          </p>
          {result.reject_reason && (
            <p className="error">{result.reject_reason}</p>
          )}
          {result.error && <p className="error">{result.error}</p>}
          {!["done", "rejected", "failed"].includes(result.status) && (
            <p className="muted">
              Still in progress; it will appear under Orders when the exchange
              confirms it.
            </p>
          )}
          <div className="row">
            <button className="primary" onClick={onClose}>
              Close
            </button>
            <Link to="/orders" onClick={onClose}>
              Open orders →
            </Link>
          </div>
        </>
      )}
    </Modal>
  );
}

interface Book {
  ts: string | null;
  bids: [string, string][];
  asks: [string, string][];
}

/** The latest stored order book snapshot (saved every ~10 s by the market data agent). */
function OrderBook({
  symbol,
  mark,
  tick,
  onPick,
}: {
  symbol: string;
  mark: number | null;
  tick?: string | number | null;
  onPick: (price: string) => void;
}) {
  const q = useQuery<Book>(
    symbol ? `/market/book/${encodeURIComponent(symbol)}?depth=10` : null,
    { pollMs: 5000 },
  );
  const b = q.data;
  if (!b || (!b.bids.length && !b.asks.length))
    return <p className="muted small">No order book snapshot stored yet.</p>;
  const max = Math.max(1, ...[...b.bids, ...b.asks].map(([, s]) => Number(s)));
  const row = (side: "bid" | "ask", [p, s]: [string, string], i: number) => (
    <tr
      key={`${side}${i}`}
      className={`book-${side} pick`}
      title="Use this price as the limit price"
      onClick={() => onPick(String(Number(p)))}
    >
      <td className={side === "bid" ? "pos" : "neg"}>{price(p, tick)}</td>
      <td className="num">
        <span
          className="depth"
          style={{ width: `${(Number(s) / max) * 100}%` }}
        />
        {fmt(s, 0)}
      </td>
    </tr>
  );
  return (
    <div className="order-book" data-testid="order-book">
      <table>
        <thead>
          <tr>
            <th>Price</th>
            <th className="num">Size</th>
          </tr>
        </thead>
        <tbody>
          {[...b.asks].reverse().map((l, i) => row("ask", l, i))}
          <tr className="book-mid">
            <td colSpan={2}>
              mark {price(mark, tick)}
              {b.bids[0] && b.asks[0]
                ? ` · spread ${fmt(Number(b.asks[0][0]) - Number(b.bids[0][0]), 2)}`
                : ""}
            </td>
          </tr>
          {b.bids.map((l, i) => row("bid", l, i))}
        </tbody>
      </table>
      <p className="muted small">
        snapshot {b.ts ? new Date(b.ts).toLocaleTimeString() : ""} · click a
        price to use it as the limit
      </p>
    </div>
  );
}

const TRADE_TABS = [
  ["positions", "Positions"],
  ["orders", "Open orders"],
  ["fills", "Fills"],
  ["history", "Order history"],
] as const;

const NO_FILTER: Filters = {
  symbol: "",
  origin: "",
  from: "",
  to: "",
  state: "",
};

function TradeTabs() {
  const [tab, setTab] = useState<(typeof TRADE_TABS)[number][0]>("positions");
  return (
    <>
      <Tabs tabs={TRADE_TABS} value={tab} onChange={setTab} />
      {tab === "positions" && <Positions />}
      {tab === "orders" && <Orders />}
      {tab === "fills" && (
        <Card title="Fills">
          <FillsTable f={NO_FILTER} />
        </Card>
      )}
      {tab === "history" && (
        <Card title="Order history">
          <OrdersTable f={NO_FILTER} />
        </Card>
      )}
    </>
  );
}
