import { useState } from "react";
import { Origin } from "../components/Origin";
import { Challenge } from "../components/Challenge";
import { ReportCard } from "../components/ReportCard";
import {
  qs,
  type ClosedPosition,
  type Fill,
  type Intent,
  type Order,
} from "../api";
import { Badge, Card, Empty, ErrorText, NoRows, Tabs } from "../components/ui";
import { duration, fmt, pnlClass, signed, time } from "../format";
import { useQuery } from "../hooks";
import { navigate } from "../router";

const TABS = [
  ["orders", "Orders"],
  ["fills", "Fills"],
  ["closed", "Closed positions"],
  ["requests", "Requests"],
  ["report", "Report card"],
  ["challenge", "Challenge"],
] as const;
type Tab = (typeof TABS)[number][0];

export interface Filters {
  symbol: string;
  origin: string;
  from: string; // yyyy-mm-dd (local)
  to: string;
  state: string;
}

/** Local dates -> ISO bounds; `to` is inclusive (up to the end of that day). */
export function bounds(f: Pick<Filters, "from" | "to">): {
  since?: string;
  until?: string;
} {
  const since = f.from
    ? new Date(`${f.from}T00:00:00`).toISOString()
    : undefined;
  let until: string | undefined;
  if (f.to) {
    const d = new Date(`${f.to}T00:00:00`);
    d.setDate(d.getDate() + 1);
    until = d.toISOString();
  }
  return { since, until };
}

export function History({ tab }: { tab?: string }) {
  const current: Tab = (TABS.find(([t]) => t === tab)?.[0] ?? "orders") as Tab;
  const [f, setF] = useState<Filters>({
    symbol: "",
    origin: "",
    from: "",
    to: "",
    state: "",
  });
  const set = (k: keyof Filters, v: string) => setF((x) => ({ ...x, [k]: v }));
  const b = bounds(f);
  const csv = `/export/trades.csv${qs({ since: b.since, until: b.until })}`;
  return (
    <Card
      title="History"
      actions={
        <a className="button" href={csv} download="trades.csv">
          Export fills CSV
        </a>
      }
    >
      <Tabs
        tabs={TABS}
        value={current}
        onChange={(t) => navigate(`/history/${t}`)}
      />
      {current === "report" && <ReportCard />}
      {current === "challenge" && <Challenge />}
      {current !== "report" && current !== "challenge" && (
        <div className="filters row">
          <input
            aria-label="Symbol filter"
            placeholder="symbol"
            value={f.symbol}
            onChange={(e) => set("symbol", e.target.value.toUpperCase())}
          />
          {current !== "closed" && current !== "requests" && (
            <input
              aria-label="Origin filter"
              placeholder="origin / strategy"
              value={f.origin}
              onChange={(e) => set("origin", e.target.value)}
            />
          )}
          <label className="inline">
            From{" "}
            <input
              type="date"
              value={f.from}
              onChange={(e) => set("from", e.target.value)}
            />
          </label>
          <label className="inline">
            To{" "}
            <input
              type="date"
              value={f.to}
              onChange={(e) => set("to", e.target.value)}
            />
          </label>
          {current === "orders" && (
            <select
              aria-label="State filter"
              value={f.state}
              onChange={(e) => set("state", e.target.value)}
            >
              <option value="">any state</option>
              <option value="closed">filled (closed)</option>
              <option value="cancelled">cancelled</option>
              <option value="open">open</option>
            </select>
          )}
        </div>
      )}
      {current === "orders" && <OrdersTable f={f} />}
      {current === "fills" && <FillsTable f={f} />}
      {current === "closed" && <ClosedTable f={f} />}
      {current === "requests" && <Requests f={f} />}
    </Card>
  );
}

export function OrdersTable({ f }: { f: Filters }) {
  const b = bounds(f);
  const q = useQuery<Order[]>(
    `/orders/history${qs({ symbol: f.symbol, origin: f.origin, state: f.state, since: b.since, until: b.until, limit: 500 })}`,
    { topics: ["orders"] },
  );
  if (q.error && q.data) return <ErrorText error={q.error} />;
  if (!q.data?.length)
    return (
      <NoRows q={q} what="your orders">
        No orders.
      </NoRows>
    );
  return (
    <div className="scroll">
      <table>
        <thead>
          <tr>
            <th>Created</th>
            <th>Symbol</th>
            <th>Side</th>
            <th>Type</th>
            <th className="num">Size</th>
            <th className="num">Limit</th>
            <th className="num">Avg fill</th>
            <th>State</th>
            <th>Reason</th>
            <th className="num">Fee paid</th>
            <th>Origin</th>
          </tr>
        </thead>
        <tbody>
          {q.data.map((o) => (
            <tr key={o.id}>
              <td className="small">{time(o.created_at)}</td>
              <td>{o.symbol}</td>
              <td className={o.side === "buy" ? "pos" : "neg"}>{o.side}</td>
              <td>{(o.stop_order_type ?? o.order_type).replace(/_/g, " ")}</td>
              <td className="num">{fmt(o.size, 0)}</td>
              <td className="num">{fmt(o.limit_price)}</td>
              <td className="num">{fmt(o.average_fill_price)}</td>
              <td>{o.state === "closed" ? "filled" : o.state}</td>
              <td className="small">{o.cancellation_reason ?? ""}</td>
              <td className="num">{fmt(o.paid_commission, 4)}</td>
              <td>
                <Origin origin={o.origin} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function FillsTable({ f }: { f: Filters }) {
  const b = bounds(f);
  const q = useQuery<Fill[]>(
    `/fills${qs({ symbol: f.symbol, origin: f.origin, since: b.since, until: b.until, limit: 500 })}`,
    {
      topics: ["fills"],
    },
  );
  if (q.error && q.data) return <ErrorText error={q.error} />;
  if (!q.data?.length)
    return (
      <NoRows q={q} what="your fills">
        No fills.
      </NoRows>
    );
  return (
    <div className="scroll">
      <table>
        <thead>
          <tr>
            <th>Time</th>
            <th>Symbol</th>
            <th>Side</th>
            <th className="num">Size</th>
            <th className="num">Price</th>
            <th>Role</th>
            <th className="num">Fee (est.)</th>
            <th className="num">Slippage vs mark</th>
            <th>Origin</th>
          </tr>
        </thead>
        <tbody>
          {q.data.map((x) => (
            <tr key={x.fill_id}>
              <td className="small">{time(x.ts)}</td>
              <td>{x.symbol}</td>
              <td className={x.side === "buy" ? "pos" : "neg"}>{x.side}</td>
              <td className="num">{fmt(x.size, 0)}</td>
              <td className="num">{fmt(x.price)}</td>
              <td>
                {x.role}
                {x.reason && x.reason !== "normal" && (
                  <Badge kind="critical">{x.reason}</Badge>
                )}
              </td>
              <td className="num">{fmt(x.fee_est, 4)}</td>
              <td
                className={`num ${pnlClass(x.slippage === null ? null : -Number(x.slippage))}`}
              >
                {x.slippage === null
                  ? "—"
                  : `${signed(x.slippage)} (${Number(x.slippage_pct).toFixed(3)}%)`}
              </td>
              <td>{x.origin}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="muted small">
        Delta's fill feed has no commission, so fees are estimated from the
        product's maker/taker rate; the fee actually paid per order is under
        Orders. Positive slippage = filled worse than the mark when the order
        was created.
      </p>
    </div>
  );
}

function ClosedTable({ f }: { f: Filters }) {
  const b = bounds(f);
  const q = useQuery<ClosedPosition[]>(
    `/positions/closed${qs({ symbol: f.symbol, since: b.since, until: b.until })}`,
    {
      topics: ["fills"],
    },
  );
  if (q.error && q.data) return <ErrorText error={q.error} />;
  if (!q.data?.length)
    return (
      <NoRows q={q} what="your closed positions">
        No closed positions.
      </NoRows>
    );
  const total = q.data.reduce((a, x) => a + Number(x.realized_pnl ?? 0), 0);
  return (
    <div className="scroll">
      <table>
        <thead>
          <tr>
            <th>Closed</th>
            <th>Symbol</th>
            <th>Side</th>
            <th className="num">Max size</th>
            <th className="num">Entry</th>
            <th className="num">Exit</th>
            <th className="num">Realized (gross)</th>
            <th className="num">Funding</th>
            <th>Duration</th>
          </tr>
        </thead>
        <tbody>
          {q.data.map((x) => (
            <tr key={`${x.symbol}-${x.closed_at}`}>
              <td className="small">{time(x.closed_at)}</td>
              <td>{x.symbol}</td>
              <td>{x.side}</td>
              <td className="num">{fmt(x.size, 0)}</td>
              <td className="num">{fmt(x.entry_price)}</td>
              <td className="num">{fmt(x.exit_price)}</td>
              <td className={`num ${pnlClass(x.realized_pnl)}`}>
                {signed(x.realized_pnl)}
              </td>
              <td className="num">
                {x.funding === null ? "n/a" : fmt(x.funding)}
              </td>
              <td>{duration(x.duration_s)}</td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr>
            <td colSpan={6}>Total</td>
            <td className={`num ${pnlClass(total)}`}>{signed(total)}</td>
            <td colSpan={2} />
          </tr>
        </tfoot>
      </table>
      <p className="muted small">
        Realized PnL is gross of fees; funding payments are not tracked yet.
      </p>
    </div>
  );
}

function Requests({ f }: { f: Filters }) {
  const [status, setStatus] = useState("");
  const q = useQuery<Intent[]>(`/intents${qs({ status, limit: 300 })}`, {
    topics: ["intents"],
  });
  const b = bounds(f);
  const rows = (q.data ?? []).filter(
    (r) =>
      (!f.symbol || r.symbol === f.symbol) &&
      (!b.since || r.created_at >= b.since) &&
      (!b.until || r.created_at < b.until),
  );
  return (
    <>
      <select
        aria-label="Status filter"
        value={status}
        onChange={(e) => setStatus(e.target.value)}
      >
        <option value="">any status</option>
        {[
          "rejected",
          "done",
          "failed",
          "unknown",
          "pending_risk",
          "approved",
          "submitting",
        ].map((s) => (
          <option key={s}>{s}</option>
        ))}
      </select>
      <ErrorText error={q.error} />
      {rows.length ? (
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>Time</th>
                <th>Origin</th>
                <th>Action</th>
                <th>Symbol</th>
                <th>Params</th>
                <th>Status</th>
                <th>Reason / error</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id}>
                  <td className="small">{time(r.created_at)}</td>
                  <td>{r.origin}</td>
                  <td>{r.action}</td>
                  <td>{r.symbol ?? ""}</td>
                  <td className="small mono">{JSON.stringify(r.params)}</td>
                  <td>
                    <Badge
                      kind={
                        r.status === "done"
                          ? "ok"
                          : r.status === "rejected" || r.status === "failed"
                            ? "critical"
                            : "info"
                      }
                    >
                      {r.status}
                    </Badge>
                  </td>
                  <td className="small">{r.reject_reason ?? r.error ?? ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <Empty>No requests.</Empty>
      )}
    </>
  );
}
