import { useState } from "react";
import { Origin } from "../components/Origin";
import { Inr } from "../components/Inr";
import { RangeBar, rMultiple } from "../components/RangeBar";
import {
  post,
  put,
  type ClosedPosition,
  type Fill,
  type IntentResult,
  type Order,
  type Position,
  type Product,
} from "../api";
import { liqDistancePct, protection, unrealizedPnl } from "../calc";
import { Card, ErrorText, Modal, NoRows, OldRows, toast } from "../components/ui";
import { duration, fmt, pnlClass, price, signed, time } from "../format";
import { useAction, useQuery } from "../hooks";
import { Link } from "../router";
import { useLive } from "../stream";

export function Positions() {
  const positions = useQuery<Position[]>("/positions", {
    topics: ["positions"],
    pollMs: 15_000,
  });
  const products = useQuery<Product[]>("/market/products");
  const fills = useQuery<Fill[]>("/fills?limit=200", { topics: ["fills"] });
  const orders = useQuery<Order[]>("/orders/open", {
    topics: ["orders"],
    pollMs: 15_000,
  });
  const marks = useLive((s) => s.marks);
  const act = useAction();
  // Trail stop / part profit on an open position: shows at once, put back if refused
  const setPlan = (symbol: string, k: "trail" | "partial", on: boolean) =>
    act.run(async () => {
      const mark = (v: boolean) =>
        positions.set((positions.data ?? []).map((p) => (p.symbol === symbol ? { ...p, [k]: v } : p)));
      mark(on);
      try {
        await put(`/positions/${encodeURIComponent(symbol)}/plan`, { [k]: on });
      } catch (e) {
        mark(!on);
        throw e;
      }
      const what = k === "trail" ? (on ? "stop-loss will trail" : "stop-loss stays put") : on ? "will take part profit" : "no part profit";
      toast("ok", `${symbol}: ${what}`);
    });
  const [close, setClose] = useState<
    { symbol: string; percent: number } | "all" | null
  >(null);
  const prod = (s: string) => products.data?.find((p) => p.symbol === s);
  const origin = (s: string) =>
    fills.data?.find((f) => f.symbol === s)?.origin ?? "—";

  return (
    <Card
      title="Positions"
      actions={
        positions.data?.length ? (
          <button className="danger" onClick={() => setClose("all")}>
            Close all
          </button>
        ) : undefined
      }
    >
      <OldRows q={positions} what="your positions" />
      <ErrorText error={act.error} />
      {positions.data?.length ? (
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>Symbol</th>
                <th>Side</th>
                <th className="num">Size</th>
                <th className="num">Entry</th>
                <th className="num">Mark</th>
                <th className="num">SL</th>
                <th className="num">TP</th>
                <th>SL → TP</th>
                <th className="num">Liq.</th>
                <th className="num">To liq.</th>
                <th className="num">Margin</th>
                <th className="num">uPnL</th>
                <th>Origin*</th>
                <th>Close</th>
              </tr>
            </thead>
            <tbody>
              {positions.data.map((x) => {
                const pr = prod(x.symbol);
                const m = marks[x.symbol]?.price ?? x.mark_price;
                const u =
                  unrealizedPnl(x.size, x.entry_price, m, pr) ??
                  x.unrealized_pnl;
                const dist = liqDistancePct(m, x.liquidation_price);
                const size = Number(x.size) || 0;
                const prot = protection(
                  x.symbol,
                  size,
                  orders.data ?? [],
                  Number(m) || null,
                );
                const r = rMultiple(
                  size > 0 ? 1 : -1,
                  Number(x.entry_price),
                  prot.sl,
                  Number(m),
                );
                const away = (p: number | null) => {
                  const mk = Number(m);
                  return p !== null && mk
                    ? ` (${((Math.abs(p - mk) / mk) * 100).toFixed(2)}%)`
                    : "";
                };
                return (
                  <tr key={x.symbol} data-testid={`pos-${x.symbol}`}>
                    <td>
                      <Link to={`/trade/${encodeURIComponent(x.symbol)}`}>
                        {x.symbol}
                      </Link>
                    </td>
                    <td data-testid={`side-${x.symbol}`}>
                      <span
                        className={`side-pill ${size > 0 ? "long" : "short"}`}
                      >
                        {size > 0 ? "LONG · buy" : "SHORT · sell"}
                      </span>
                    </td>
                    <td className={`num ${pnlClass(x.size)}`}>
                      {signed(x.size, 0)}
                    </td>
                    <td className="num">
                      {price(x.entry_price, pr?.tick_size)}
                    </td>
                    <td className="num">{price(m, pr?.tick_size)}</td>
                    <td className="num" data-testid={`sl-${x.symbol}`}>
                      {prot.sl !== null ? (
                        <span className="neg">
                          {price(prot.sl, pr?.tick_size)}
                          <span className="muted small">{away(prot.sl)}</span>
                        </span>
                      ) : (
                        <span
                          className="warn"
                          title="No stop-loss order protects this position"
                        >
                          none
                        </span>
                      )}
                      <span className="plan-cell">
                        <label
                          className="check trail-box small"
                          title="Trail stop: break-even (plus fees) at +1R, then follows the price from +1.5R. Off: the stop stays where you put it."
                        >
                          <input
                            type="checkbox"
                            data-testid={`trail-${x.symbol}`}
                            checked={Boolean(x.trail)}
                            disabled={act.busy}
                            onChange={(e) => void setPlan(x.symbol, "trail", e.target.checked)}
                          />{" "}
                          Trail
                        </label>
                        <label
                          className="check trail-box small"
                          title={x.partial_done ? "Part profit already taken on this position" : "Part profit: close part of the position at +R (Risk page)."}
                        >
                          <input
                            type="checkbox"
                            data-testid={`partial-${x.symbol}`}
                            checked={Boolean(x.partial) || Boolean(x.partial_done)}
                            disabled={act.busy || Boolean(x.partial_done)}
                            onChange={(e) => void setPlan(x.symbol, "partial", e.target.checked)}
                          />{" "}
                          {x.partial_done ? "Part taken ✓" : "Part profit"}
                        </label>
                      </span>
                    </td>
                    <td className="num" data-testid={`tp-${x.symbol}`}>
                      {prot.tp !== null ? (
                        <span className="pos">
                          {price(prot.tp, pr?.tick_size)}
                          <span className="muted small">{away(prot.tp)}</span>
                        </span>
                      ) : (
                        <span className="muted">—</span>
                      )}
                    </td>
                    <td className="pos-range" data-testid={`range-${x.symbol}`}>
                      {prot.sl !== null && prot.tp !== null ? (
                        <RangeBar
                          dir={size > 0 ? 1 : -1}
                          entry={Number(x.entry_price)}
                          sl={prot.sl}
                          tp={prot.tp}
                          price={Number(m) || null}
                          fmt={(v) => price(v, pr?.tick_size)}
                        />
                      ) : (
                        <span className="muted small">needs SL and TP</span>
                      )}
                    </td>
                    <td className="num">
                      {price(x.liquidation_price, pr?.tick_size)}
                    </td>
                    <td
                      className={`num ${dist !== null && dist < 5 ? "neg" : ""}`}
                    >
                      {dist === null ? "—" : `${dist.toFixed(1)}%`}
                    </td>
                    <td className="num">{fmt(x.margin)}</td>
                    <td className={`num ${pnlClass(u)}`}>
                      {signed(u)}
                      <Inr usd={u} signed />
                      {r !== null && (
                        <span className="small" data-testid={`r-${x.symbol}`}>
                          {" "}
                          ({r >= 0 ? "+" : "−"}
                          {Math.abs(r).toFixed(2)}R)
                        </span>
                      )}
                    </td>
                    <td>
                      <Origin origin={origin(x.symbol)} />
                    </td>
                    <td className="nowrap">
                      {[25, 50, 75, 100].map((p) => (
                        <button
                          key={p}
                          className="small"
                          onClick={() =>
                            setClose({ symbol: x.symbol, percent: p })
                          }
                        >
                          {p}%
                        </button>
                      ))}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <p className="muted small">
            Mark and uPnL update live. SL / TP: the nearest stop-loss and
            take-profit orders protecting the position (bracket legs or
            reduce-only exits), with their distance from the mark. Origin* =
            origin of the latest fill (positions are netted per symbol on
            Delta). Trail: the stop-loss moves to break-even, then follows the
            price. Part profit: part of the position closes early at +R. Tick them
            on the order or here; the Risk page can switch them on for every order.
          </p>
        </div>
      ) : (
        <NoRows q={positions} what="your positions">
          No open positions.
        </NoRows>
      )}
      {close && <CloseDialog target={close} onClose={() => setClose(null)} />}
      <RecentlyClosed />
    </Card>
  );
}

/** The latest closed positions (round trips) with their result. Gross of fees and funding;
 * the Journal shows the net and the story of each trade. */
function RecentlyClosed() {
  const q = useQuery<ClosedPosition[]>("/positions/closed", {
    topics: ["fills", "positions"],
  });
  const rows = (q.data ?? []).slice(0, 10);
  const total = rows.reduce((a, r) => a + (Number(r.realized_pnl) || 0), 0);
  return (
    <div className="recently-closed" data-testid="recently-closed">
      <h4>
        Recently closed{" "}
        {rows.length > 0 && (
          <span className={`small ${pnlClass(total)}`}>
            ({signed(total)} USD over the last {rows.length})
          </span>
        )}
      </h4>
      {rows.length === 0 ? (
        <NoRows q={q} what="your closed positions">
          No closed positions yet.
        </NoRows>
      ) : (
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>Closed</th>
                <th>Symbol</th>
                <th>Side</th>
                <th className="num">Size</th>
                <th className="num">Entry</th>
                <th className="num">Exit</th>
                <th className="num">PnL (gross)</th>
                <th className="num">Held</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={`${r.symbol}-${r.closed_at}`}>
                  <td className="nowrap">{time(r.closed_at)}</td>
                  <td>{r.symbol}</td>
                  <td>
                    <span className={`side-pill ${r.side}`}>
                      {r.side.toUpperCase()}
                    </span>
                  </td>
                  <td className="num">{fmt(r.size, 0)}</td>
                  <td className="num">{price(r.entry_price)}</td>
                  <td className="num">{price(r.exit_price)}</td>
                  <td className={`num ${pnlClass(r.realized_pnl)}`}>
                    {signed(r.realized_pnl)} USD
                  </td>
                  <td className="num">{duration(r.duration_s)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="muted small">
            PnL here is before fees and funding.{" "}
            <Link to="/journal">Journal</Link> shows the net result and what
            happened in each trade.
          </p>
        </div>
      )}
    </div>
  );
}

function CloseDialog({
  target,
  onClose,
}: {
  target: { symbol: string; percent: number } | "all";
  onClose: () => void;
}) {
  const a = useAction();
  const go = () =>
    a.run(async () => {
      const r =
        target === "all"
          ? await post<IntentResult>("/positions/close-all?wait_s=10")
          : await post<IntentResult>(
              `/positions/${encodeURIComponent(target.symbol)}/close?wait_s=8`,
              {
                percent: target.percent,
              },
            );
      toast(
        r.status === "done"
          ? "ok"
          : r.status === "rejected" || r.status === "failed"
            ? "error"
            : "info",
        `Close ${target === "all" ? "all" : target.symbol}: ${r.status}${r.reject_reason ? ` (${r.reject_reason})` : ""}${r.error ? ` (${r.error})` : ""}`,
      );
      onClose();
    });
  return (
    <Modal title="Close position?" danger onClose={onClose}>
      <p>
        {target === "all"
          ? "Close ALL positions at market (reduce-only)."
          : `Close ${target.percent}% of ${target.symbol} at market (reduce-only).`}
      </p>
      <div className="row">
        <button className="danger" onClick={() => void go()} disabled={a.busy}>
          {a.busy ? "Closing…" : "Close"}
        </button>
        <button onClick={onClose}>Cancel</button>
      </div>
      <ErrorText error={a.error} />
    </Modal>
  );
}
