import { useState } from "react";
import { Origin } from "../components/Origin";
import { del, patch, type IntentResult, type Order, type Product } from "../api";
import { Card, ErrorText, Modal, NoRows, OldRows, toast } from "../components/ui";
import { fmt, price, time } from "../format";
import { useAction, useQuery } from "../hooks";

function report(what: string, r: IntentResult) {
  const bad = r.status === "rejected" || r.status === "failed";
  toast(bad ? "error" : r.status === "done" ? "ok" : "info", `${what}: ${r.status}${r.reject_reason ? ` (${r.reject_reason})` : ""}${r.error ? ` (${r.error})` : ""}`);
}

export function Orders() {
  const orders = useQuery<Order[]>("/orders/open", { topics: ["orders"], pollMs: 15_000 });
  const products = useQuery<Product[]>("/market/products");
  const [edit, setEdit] = useState<Order | null>(null);
  const [cancelAll, setCancelAll] = useState(false);
  const a = useAction();
  const tick = (s: string) => products.data?.find((p) => p.symbol === s)?.tick_size;

  const cancel = (o: Order) =>
    a.run(async () => report(`Cancel #${o.id}`, await del<IntentResult>(`/orders/${o.id}?symbol=${encodeURIComponent(o.symbol)}&wait_s=8`)));

  return (
    <Card
      title="Open orders"
      actions={
        orders.data?.length ? (
          <button className="danger" onClick={() => setCancelAll(true)}>
            Cancel all
          </button>
        ) : undefined
      }
    >
      <OldRows q={orders} what="your open orders" />
      <ErrorText error={a.error} />
      {orders.data?.length ? (
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>Symbol</th>
                <th>Side</th>
                <th>Type</th>
                <th className="num">Size</th>
                <th className="num">Unfilled</th>
                <th className="num">Limit</th>
                <th className="num">Trigger</th>
                <th>Flags</th>
                <th>Origin</th>
                <th>Created</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {orders.data.map((o) => (
                <tr key={o.id} data-testid={`order-${o.id}`}>
                  <td>{o.symbol}</td>
                  <td className={o.side === "buy" ? "pos" : "neg"}>{o.side}</td>
                  <td>{(o.stop_order_type ?? o.order_type).replace(/_/g, " ")}</td>
                  <td className="num">{fmt(o.size, 0)}</td>
                  <td className="num">{fmt(o.unfilled_size, 0)}</td>
                  <td className="num">{price(o.limit_price, tick(o.symbol))}</td>
                  <td className="num">{price(o.stop_price, tick(o.symbol))}</td>
                  <td className="small">
                    {[o.reduce_only && "reduce-only", o.post_only && "post-only", o.time_in_force].filter(Boolean).join(" · ")}
                  </td>
                  <td>
                    <Origin origin={o.origin} />
                  </td>
                  <td className="small">{time(o.created_at)}</td>
                  <td className="nowrap">
                    <button className="small" onClick={() => setEdit(o)}>
                      Modify
                    </button>
                    <button className="small danger" onClick={() => void cancel(o)} disabled={a.busy}>
                      Cancel
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="muted small">Take-profit / stop-loss legs of a bracket are stop orders here: modify their trigger price.</p>
        </div>
      ) : (
        <NoRows q={orders} what="your open orders">
          No open orders.
        </NoRows>
      )}
      {edit && <ModifyDialog order={edit} onClose={() => setEdit(null)} />}
      {cancelAll && <CancelAllDialog symbols={[...new Set(orders.data?.map((o) => o.symbol))]} onClose={() => setCancelAll(false)} />}
    </Card>
  );
}

function ModifyDialog({ order, onClose }: { order: Order; onClose: () => void }) {
  const [size, setSize] = useState(String(order.size ?? ""));
  const [limit, setLimit] = useState(order.limit_price === null ? "" : String(order.limit_price));
  const [stop, setStop] = useState(order.stop_price === null ? "" : String(order.stop_price));
  const a = useAction();
  const body: Record<string, unknown> = { symbol: order.symbol };
  if (size.trim() && size.trim() !== String(order.size)) body.size = Number(size);
  if (limit.trim() && limit.trim() !== String(order.limit_price)) body.limit_price = limit.trim();
  if (stop.trim() && stop.trim() !== String(order.stop_price)) body.stop_price = stop.trim();
  const changed = Object.keys(body).length > 1;
  const go = () =>
    a.run(async () => {
      report(`Modify #${order.id}`, await patch<IntentResult>(`/orders/${order.id}?wait_s=8`, body));
      onClose();
    });
  return (
    <Modal title={`Modify order #${order.id}`} onClose={onClose}>
      <p className="muted">
        {order.side} {order.symbol} · {order.order_type.replace(/_/g, " ")}
      </p>
      <label>
        Total size (contracts)
        <input inputMode="numeric" value={size} onChange={(e) => setSize(e.target.value)} />
      </label>
      {order.limit_price !== null && (
        <label>
          Limit price
          <input inputMode="decimal" value={limit} onChange={(e) => setLimit(e.target.value)} />
        </label>
      )}
      {order.stop_price !== null && (
        <label>
          Trigger price (TP / SL)
          <input inputMode="decimal" value={stop} onChange={(e) => setStop(e.target.value)} />
        </label>
      )}
      <div className="row">
        <button className="primary" disabled={!changed || a.busy} onClick={() => void go()}>
          Modify
        </button>
        <button onClick={onClose}>Cancel</button>
      </div>
      <ErrorText error={a.error} />
    </Modal>
  );
}

function CancelAllDialog({ symbols, onClose }: { symbols: string[]; onClose: () => void }) {
  const [symbol, setSymbol] = useState("");
  const a = useAction();
  const go = () =>
    a.run(async () => {
      report("Cancel all", await del<IntentResult>(`/orders?wait_s=10${symbol ? `&symbol=${encodeURIComponent(symbol)}` : ""}`));
      onClose();
    });
  return (
    <Modal title="Cancel all open orders?" danger onClose={onClose}>
      <label>
        Which
        <select value={symbol} onChange={(e) => setSymbol(e.target.value)}>
          <option value="">every symbol</option>
          {symbols.map((s) => (
            <option key={s}>{s}</option>
          ))}
        </select>
      </label>
      <div className="row">
        <button className="danger" onClick={() => void go()} disabled={a.busy}>
          Cancel orders
        </button>
        <button onClick={onClose}>Keep them</button>
      </div>
      <ErrorText error={a.error} />
    </Modal>
  );
}
