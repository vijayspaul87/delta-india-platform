import { useEffect, useMemo, useState } from "react";
import {
  newKey,
  post,
  type AppConfig,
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
  positionEffect,
  type Kind,
  type Ticket,
} from "../calc";
import { Badge, Card, ErrorText, Modal, Tabs, toast } from "../components/ui";
import { fmt, num, pct, price, rate } from "../format";
import { useAction, useDebounced, useMark, useQuery } from "../hooks";
import { Link, navigate } from "../router";
import { Charts } from "./Charts";
import { Orders } from "./Orders";
import { Positions } from "./Positions";

export function Trade({ cfg, symbol }: { cfg: AppConfig; symbol?: string }) {
  const products = useQuery<Product[]>("/market/products");
  const sym = symbol ?? cfg.symbols[0] ?? "";
  const product = products.data?.find((p) => p.symbol === sym);
  const [draft, setT] = useState<Ticket>(() => emptyTicket(sym));
  const t = useMemo(() => ({ ...draft, symbol: sym }), [draft, sym]);

  const quote = useQuery<Quote>(
    sym ? `/market/quote/${encodeURIComponent(sym)}` : null,
    { pollMs: 5000 },
  );
  const liveMark = useMark(sym);
  const mark = liveMark ?? num(quote.data?.mark_price) ?? null;
  const built = useMemo(() => buildOrder(t, mark), [t, mark]);
  const bodyKey = built.body ? JSON.stringify(built.body) : null;
  const debouncedKey = useDebounced(bodyKey, 400);
  const [pv, setPv] = useState<{
    key: string;
    p: Preview | null;
    err: string | null;
  } | null>(null);
  const [review, setReview] = useState(false);
  // only show the preview that matches the ticket as it is now
  const preview = pv && pv.key === bodyKey ? pv.p : null;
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
  }, [debouncedKey]);

  const set = <K extends keyof Ticket>(k: K, v: Ticket[K]) =>
    setT((x) => ({ ...x, [k]: v }));
  const tick = product?.tick_size;
  const fillPrice = (k: "limitPrice" | "stopPrice") =>
    mark && set(k, String(mark));

  return (
    <div className="trade-screen">
      <div className="ts-chart">
        <Charts cfg={cfg} symbol={sym} embedded />
      </div>
      <div className="ts-side">
        <Card title="Market">
          <div className="row">
            <select
              aria-label="Symbol"
              value={sym}
              onChange={(e) =>
                navigate(`/trade/${encodeURIComponent(e.target.value)}`)
              }
            >
              {!products.data?.some((p) => p.symbol === sym) && (
                <option value={sym}>{sym}</option>
              )}
              {products.data?.map((p) => (
                <option key={p.symbol} value={p.symbol}>
                  {p.symbol}
                  {p.streamed ? "" : " (no market data)"}
                </option>
              ))}
            </select>
          </div>
          {product && !product.streamed && (
            <p className="warn">
              No market data is recorded for {sym} (not in MD_SYMBOLS): Risk
              will reject orders without a fresh mark price.
            </p>
          )}
          <QuoteView q={quote.data} mark={mark} tick={tick} />
          <LeverageControl
            symbol={sym}
            quote={quote.data}
            product={product}
            onChanged={quote.reload}
          />
          <ErrorText error={quote.error} />
        </Card>

        <Card title="Order ticket">
          <form
            className="ticket"
            onSubmit={(e) => {
              e.preventDefault();
              if (built.body) setReview(true);
            }}
          >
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
            <label>
              Size (contracts
              {product?.contract_value
                ? ` × ${product.contract_value} ${product.contract_unit_currency ?? ""}`
                : ""}
              )
              <input
                name="size"
                inputMode="numeric"
                value={t.size}
                onChange={(e) => set("size", e.target.value)}
              />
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
                  <button type="button" onClick={() => fillPrice("stopPrice")}>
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
                  <button type="button" onClick={() => fillPrice("limitPrice")}>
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
                  onChange={(e) => set("bracket", e.target.checked)}
                />{" "}
                Bracket (TP / SL)
              </label>
            </div>
            {t.bracket && (
              <div className="row">
                <label className="inline">
                  Stop-loss
                  <input
                    name="sl"
                    inputMode="decimal"
                    value={t.stopLoss}
                    onChange={(e) => set("stopLoss", e.target.value)}
                  />
                </label>
                <label className="inline">
                  Take-profit
                  <input
                    name="tp"
                    inputMode="decimal"
                    value={t.takeProfit}
                    onChange={(e) => set("takeProfit", e.target.value)}
                  />
                </label>
              </div>
            )}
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
            <button
              type="submit"
              className={`primary ${t.side}`}
              disabled={!built.body}
            >
              Review {t.side} order
            </button>
          </form>
        </Card>

        <Card title="Before you confirm">
          {preview ? (
            <PreviewView p={preview} tick={tick} />
          ) : (
            <p className="muted">
              {previewErr ?? "Fill in the ticket to see costs and risk checks."}
            </p>
          )}
        </Card>
      </div>
      <div className="ts-bottom">
        <div className="ts-tabs">
          <TradeTabs />
        </div>
        <Card title="Order book">
          <OrderBook symbol={sym} mark={mark} tick={tick} />
        </Card>
      </div>
      {review && built.body && (
        <ReviewDialog
          body={built.body}
          preview={preview}
          cfg={cfg}
          tick={tick}
          onClose={() => setReview(false)}
        />
      )}
    </div>
  );
}

function QuoteView({
  q,
  mark,
  tick,
}: {
  q?: Quote;
  mark: number | null;
  tick?: string | number | null;
}) {
  return (
    <dl className="quote">
      <dt>Mark</dt>
      <dd data-testid="mark">{price(mark, tick)}</dd>
      <dt>Last</dt>
      <dd>{price(q?.last_price, tick)}</dd>
      <dt>Bid / Ask</dt>
      <dd>
        {price(q?.best_bid, tick)} / {price(q?.best_ask, tick)}
      </dd>
      <dt>24h (mark)</dt>
      <dd
        className={
          num(q?.change_24h_pct) && (num(q?.change_24h_pct) as number) < 0
            ? "neg"
            : "pos"
        }
      >
        {pct(q?.change_24h_pct)}
      </dd>
      <dt>Funding</dt>
      <dd>{rate(q?.funding_rate)}</dd>
    </dl>
  );
}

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
    <div className="row lev">
      <span>
        Leverage: <b>{quote?.leverage ? `${fmt(quote.leverage, 0)}x` : "—"}</b>{" "}
        <span className="muted small">({quote?.leverage_source ?? "…"})</span>
      </span>
      <button
        type="button"
        onClick={() => (
          setValue(String(num(quote?.leverage) ?? "")),
          setOpen(true)
        )}
      >
        Change…
      </button>
      {open && (
        <Modal title={`Leverage for ${symbol}`} onClose={() => setOpen(false)}>
          <label>
            New leverage (max {fmt(product?.max_leverage, 0)}x on Delta; Risk
            limit applies)
            <input
              autoFocus
              inputMode="decimal"
              value={value}
              onChange={(e) => setValue(e.target.value)}
            />
          </label>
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
      <h4>
        Risk check:{" "}
        {p.risk.approved ? (
          <Badge kind="ok">would pass</Badge>
        ) : (
          <Badge kind="critical">would be rejected</Badge>
        )}
      </h4>
      <ul className="checks" data-testid="risk-checks">
        {p.risk.checks.map((c) => (
          <li key={c.check} className={c.ok ? "ok" : "fail"}>
            {c.ok ? "✓" : "✗"} {c.check.replace(/_/g, " ")}{" "}
            {c.detail && <span className="muted small">{c.detail}</span>}
          </li>
        ))}
      </ul>
      {p.step_up_required && (
        <p className="warn">
          Above {fmt(p.stepup_threshold, 0)} USD: you will confirm twice and{" "}
          {p.stepped_up ? "may" : "will"} be asked for a code or passkey.
        </p>
      )}
      <p className="muted small">{p.note}</p>
    </div>
  );
}

function ReviewDialog({
  body,
  preview,
  cfg,
  tick,
  onClose,
}: {
  body: Record<string, unknown>;
  preview: Preview | null;
  cfg: AppConfig;
  tick?: string | number | null;
  onClose: () => void;
}) {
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
    needsSecondConfirm(num(preview?.notional), cfg.stepup_order_notional) &&
    !body.reduce_only;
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
            <p className="error">
              Risk would reject this now: {preview.risk.reason}
            </p>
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
}: {
  symbol: string;
  mark: number | null;
  tick?: string | number | null;
}) {
  const q = useQuery<Book>(
    symbol ? `/market/book/${encodeURIComponent(symbol)}?depth=8` : null,
    { pollMs: 5000 },
  );
  const b = q.data;
  if (!b || (!b.bids.length && !b.asks.length))
    return <p className="muted small">No order book snapshot stored yet.</p>;
  const max = Math.max(1, ...[...b.bids, ...b.asks].map(([, s]) => Number(s)));
  const row = (side: "bid" | "ask", [p, s]: [string, string], i: number) => (
    <tr key={`${side}${i}`} className={`book-${side}`}>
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
        snapshot {b.ts ? new Date(b.ts).toLocaleTimeString() : ""}, refreshed
        every few seconds
      </p>
    </div>
  );
}

const TRADE_TABS = [
  ["positions", "Positions"],
  ["orders", "Open orders"],
] as const;

function TradeTabs() {
  const [tab, setTab] = useState<(typeof TRADE_TABS)[number][0]>("positions");
  return (
    <>
      <Tabs tabs={TRADE_TABS} value={tab} onChange={setTab} />
      {tab === "positions" ? <Positions /> : <Orders />}
    </>
  );
}
