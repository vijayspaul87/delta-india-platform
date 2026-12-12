import { useState } from "react";
import {
  post,
  type Fill,
  type IntentResult,
  type Order,
  type Position,
  type Product,
} from "../api";
import { liqDistancePct, protection, unrealizedPnl } from "../calc";
import { Card, Empty, ErrorText, Modal, toast } from "../components/ui";
import { fmt, pnlClass, price, signed } from "../format";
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
      <ErrorText error={positions.error} />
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
                    <td className="num">
                      {price(x.liquidation_price, pr?.tick_size)}
                    </td>
                    <td
                      className={`num ${dist !== null && dist < 5 ? "neg" : ""}`}
                    >
                      {dist === null ? "—" : `${dist.toFixed(1)}%`}
                    </td>
                    <td className="num">{fmt(x.margin)}</td>
                    <td className={`num ${pnlClass(u)}`}>{signed(u)}</td>
                    <td>{origin(x.symbol)}</td>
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
            Delta).
          </p>
        </div>
      ) : (
        <Empty>No open positions.</Empty>
      )}
      {close && <CloseDialog target={close} onClose={() => setClose(null)} />}
    </Card>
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
