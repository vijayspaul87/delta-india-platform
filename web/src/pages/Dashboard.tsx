import { useState } from "react";
import { BotCard } from "./Bot";
import { deadmanStatus } from "../deadman";
import type { AlertRow, Dec, Intent, Pnl, Position, Product } from "../api";
import { unrealizedPnl } from "../calc";
import { Inr } from "../components/Inr";
import { BotLeaderboard } from "../components/BotLeaderboard";
import { MissedIdeasCard } from "../components/MissedIdeasCard";
import { CriticalNews, EconCalendar } from "../components/MarketNews";
import { Badge, Card, ErrorText, NoRows, OldRows, Tabs } from "../components/ui";
import { ago, fmt, pnlClass, price, signed, time } from "../format";
import { useNow, useQuery } from "../hooks";
import { Link } from "../router";
import { useLive } from "../stream";

const PERIODS = [
  ["day", "Today"],
  ["week", "7 days"],
  ["month", "30 days"],
] as const;

export function Dashboard() {
  const [period, setPeriod] = useState<(typeof PERIODS)[number][0]>("day");
  const pnl = useQuery<Pnl>(`/pnl?period=${period}`, {
    topics: ["fills", "positions"],
    pollMs: 30_000,
  });
  const positions = useQuery<Position[]>("/positions", {
    topics: ["positions"],
  });
  const products = useQuery<Product[]>("/market/products");
  const alerts = useQuery<AlertRow[]>("/alerts?limit=5", {
    topics: ["alerts"],
  });
  const rejects = useQuery<Intent[]>("/intents?status=rejected&limit=5", {
    topics: ["intents"],
  });
  const marks = useLive((s) => s.marks);
  const p = pnl.data;
  const prod = (sym: string) => products.data?.find((x) => x.symbol === sym);
  const livePnl = (positions.data ?? []).reduce((acc, x) => {
    const m = marks[x.symbol]?.price;
    const v = m
      ? unrealizedPnl(x.size, x.entry_price, m, prod(x.symbol))
      : Number(x.unrealized_pnl ?? 0);
    return acc + (v ?? 0);
  }, 0);

  return (
    <div className="grid">
      <Card
        title="Equity"
        actions={<Tabs tabs={PERIODS} value={period} onChange={setPeriod} />}
      >
        <ErrorText error={pnl.error} />
        <div className="stats">
          <Stat
            label={`Equity (${p?.asset ?? "USD"})`}
            value={fmt(p?.equity_now)}
            usd={p?.equity_now}
          />
          <Stat
            label="Change"
            value={signed(p?.equity_change)}
            cls={pnlClass(p?.equity_change)}
            usd={p?.equity_change}
            plus
          />
          <Stat
            label="Realized (gross)"
            value={signed(p?.realized_pnl_gross)}
            cls={pnlClass(p?.realized_pnl_gross)}
            usd={p?.realized_pnl_gross}
            plus
          />
          <Stat
            label="Unrealized (live)"
            value={signed(livePnl)}
            cls={pnlClass(livePnl)}
            usd={livePnl}
            plus
          />
          <Stat
            label="Round trips"
            value={p ? `${p.closed_positions} (${p.wins} won)` : "—"}
          />
        </div>
        <p className="muted small">{p?.note}</p>
      </Card>

      <Card
        title="Open positions"
        actions={<Link to="/positions">All positions →</Link>}
      >
        <OldRows q={positions} what="your positions" />
        {positions.data?.length ? (
          <table>
            <thead>
              <tr>
                <th>Symbol</th>
                <th className="num">Size</th>
                <th className="num">Entry</th>
                <th className="num">Mark</th>
                <th className="num">uPnL</th>
              </tr>
            </thead>
            <tbody>
              {positions.data.map((x) => {
                const pr = prod(x.symbol);
                const m = marks[x.symbol]?.price ?? x.mark_price;
                const u = unrealizedPnl(x.size, x.entry_price, m, pr);
                return (
                  <tr key={x.symbol}>
                    <td>{x.symbol}</td>
                    <td className={`num ${pnlClass(x.size)}`}>
                      {fmt(x.size, 0)}
                    </td>
                    <td className="num">
                      {price(x.entry_price, pr?.tick_size)}
                    </td>
                    <td className="num">{price(m, pr?.tick_size)}</td>
                    <td className={`num ${pnlClass(u)}`}>{signed(u)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        ) : (
          <NoRows q={positions} what="your positions">
            No open positions.
          </NoRows>
        )}
      </Card>

      <div className="dash-pair">
        <EconCalendar limit={4} />
        <CriticalNews />
      </div>
      <BotLeaderboard compact />
      <BotCard />
      <MissedIdeasCard />
      <AgentHealthCard />

      <Card
        title="Recent alerts"
        actions={<Link to="/settings/alerts">History →</Link>}
      >
        {alerts.data?.length ? (
          <ul className="list">
            {alerts.data.map((a) => (
              <li key={a.id}>
                <Badge kind={a.severity}>{a.severity}</Badge> {a.title}{" "}
                <span className="muted small">{time(a.ts)}</span>
              </li>
            ))}
          </ul>
        ) : (
          <NoRows q={alerts} what="the alerts">
            No alerts yet.
          </NoRows>
        )}
      </Card>

      <Card
        title="Recent risk rejections"
        actions={<Link to="/history/requests">All requests →</Link>}
      >
        {rejects.data?.length ? (
          <ul className="list">
            {rejects.data.map((r) => (
              <li key={r.id}>
                <b>{r.symbol ?? r.action}</b> {r.action}:{" "}
                <span className="neg">{r.reject_reason}</span>{" "}
                <span className="muted small">{time(r.created_at)}</span>
              </li>
            ))}
          </ul>
        ) : (
          <NoRows q={rejects} what="the refused orders">
            None.
          </NoRows>
        )}
      </Card>
    </div>
  );
}

function Stat({
  label,
  value,
  cls,
  usd,
  plus = false,
}: {
  label: string;
  value: string;
  cls?: string;
  usd?: Dec | null;
  plus?: boolean;
}) {
  return (
    <div className="stat">
      <div className="muted small">{label}</div>
      <div className={`value ${cls ?? ""}`}>{value}</div>
      {usd !== undefined && <Inr usd={usd} signed={plus} />}
    </div>
  );
}

const AGENTS = [
  "market_data",
  "risk",
  "execution",
  "reconciliation",
  "strategy_runner",
  "alerts",
];

export function AgentHealthCard() {
  const health = useLive((s) => s.health);
  const now = useNow(2000);
  const dm = deadmanStatus(health, now / 1000);
  return (
    <Card title="Agents">
      <div className="agents">
        {AGENTS.map((name) => {
          const h = health[name];
          const ts = h && typeof h.ts === "number" ? h.ts : null;
          const age = ts ? now / 1000 - ts : null;
          const ok = age !== null && age < 30;
          return (
            <div
              key={name}
              className={`agent ${ok ? "ok" : h ? "stale" : "down"}`}
              data-testid={`agent-${name}`}
            >
              <div className="name">{name.replace("_", " ")}</div>
              <div className="small">
                {ok ? "running" : h ? `stale · ${ago(ts)}` : "not running"}
              </div>
              {name === "execution" && ok && (
                <div
                  className={`small ${dm.state === "ok" ? "pos" : "neg"}`}
                  data-testid="deadman-detail"
                >
                  {dm.label}
                  {dm.state === "failing" && (
                    <div className="muted">{dm.detail}</div>
                  )}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </Card>
  );
}
