import {
  ColorType,
  LineSeries,
  createChart,
  type UTCTimestamp,
} from "lightweight-charts";
import { chartColors, getTheme } from "../theme";
import { textScale } from "../textSize";
import { useEffect, useRef, useState } from "react";
import { ApiError, get, post, type Strategy } from "../api";
import { fmt, time } from "../format";
import { useAction, useQuery } from "../hooks";
import { Badge, Empty, ErrorText, toast } from "./ui";
import type { StrategySchema } from "./StrategyForm";

interface Stats {
  trades: number;
  win_rate: number;
  avg_r: number;
  profit_factor: number | null;
  return_pct: number;
  max_dd_pct: number;
}

interface BtTrade {
  setup: string;
  side: number;
  entry_time: number;
  exit_time: number;
  entry: number;
  exit: number;
  reason: string;
  pnl: number;
  r: number;
}

interface BtResult {
  all: Stats;
  in_sample?: Stats;
  out_of_sample?: Stats;
  by_setup: Record<string, Stats>;
  by_month: Record<string, Stats>;
  exits: Record<string, number>;
  equity: [number, number][];
  trades: BtTrade[];
  config: {
    symbol: string;
    price: string;
    bars: number;
    from: number | null;
    to: number | null;
    risk_pct: number;
    short_history: boolean;
    warmup_minutes: number;
    params: Record<string, unknown>;
  };
}

interface Backtest {
  id: string;
  strategy: string;
  request: {
    symbol?: string | null;
    days: number;
    price: string;
    risk_pct: number;
  };
  status: "running" | "done" | "failed";
  error: string | null;
  summary: Record<string, Stats> | null;
  created_at: string;
  result?: BtResult | null;
  params?: Record<string, unknown>;
}

const DAYS = [30, 60, 90, 180, 365];
const BYBIT_DAYS = [...DAYS, 730, 1095]; // Bybit history: up to three years
const START_EQUITY = 10_000; // the simulator's starting equity (USD)
const date = (t: number | null) =>
  t ? new Date(t * 1000).toISOString().slice(0, 10) : "—";
const rCls = (v: number) => (v > 0 ? "pos" : v < 0 ? "neg" : "");

function EquityChart({
  points,
  start,
}: {
  points: [number, number][];
  start: number;
}) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!box.current) return;
    const c = createChart(box.current, {
      autoSize: true,
      layout: {
        background: {
          type: ColorType.Solid,
          color: chartColors(getTheme()).bg,
        },
        textColor: chartColors(getTheme()).text,
        fontSize: Math.round(12 * textScale()),
        attributionLogo: false,
      },
      grid: {
        vertLines: { color: chartColors(getTheme()).grid },
        horzLines: { color: chartColors(getTheme()).grid },
      },
      timeScale: {
        timeVisible: true,
        borderColor: chartColors(getTheme()).border,
      },
      rightPriceScale: { borderColor: chartColors(getTheme()).border },
    });
    const s = c.addSeries(LineSeries, {
      color: "#58a6ff",
      lineWidth: 2,
      priceLineVisible: false,
    });
    // one point per closed trade; equal times (two trades closing together) keep the last
    const seen = new Map<number, number>();
    for (const [t, e] of points) seen.set(t, e);
    s.setData(
      [...seen]
        .sort((a, b) => a[0] - b[0])
        .map(([t, e]) => ({ time: t as UTCTimestamp, value: e })),
    );
    s.createPriceLine({
      price: start,
      color: "#8b96a3",
      lineWidth: 1,
      lineStyle: 2,
      title: "start",
    });
    c.timeScale().fitContent();
    return () => c.remove();
  }, [points, start]);
  return <div className="equity-chart" ref={box} data-testid="equity-chart" />;
}

function StatsRow({ name, s }: { name: string; s?: Stats }) {
  if (!s) return null;
  return (
    <tr>
      <td>{name}</td>
      <td>{s.trades}</td>
      <td>{s.win_rate}%</td>
      <td className={rCls(s.avg_r)}>
        {s.avg_r >= 0 ? "+" : ""}
        {s.avg_r.toFixed(2)}R
      </td>
      <td>{s.profit_factor ?? "—"}</td>
      <td className={rCls(s.return_pct)}>
        {s.return_pct >= 0 ? "+" : ""}
        {s.return_pct}%
      </td>
      <td>{s.max_dd_pct}%</td>
    </tr>
  );
}

const STATS_HEAD = (
  <tr>
    <th />
    <th>Trades</th>
    <th>Win</th>
    <th>Avg per trade</th>
    <th>Profit factor</th>
    <th>Return</th>
    <th>Max DD</th>
  </tr>
);

function Result({ bt }: { bt: Backtest }) {
  const r = bt.result;
  if (!r) return null;
  const c = r.config;
  const setups = Object.entries(r.by_setup);
  return (
    <div data-testid="backtest-result">
      <p className="small">
        <b>{bt.strategy}</b> on {c.symbol} (
        {c.price === "bybit" ? "Bybit history" : `${c.price} price`}),{" "}
        {date(c.from)} → {date(c.to)}, {c.bars} bars of{" "}
        {String(c.params.ltf_minutes)}m, risk {c.risk_pct}% per trade, after
        fees (incl. GST) and slippage.
      </p>
      {c.short_history && (
        <p className="warn small">
          Short history: the indicators need about{" "}
          {Math.round(c.warmup_minutes / 1440)} days to warm up, so early
          signals here are less reliable. Backfill more 1m candles for a fuller
          test.
        </p>
      )}
      <div className="scroll">
        <table>
          <thead>{STATS_HEAD}</thead>
          <tbody>
            <StatsRow name="Whole period" s={r.all} />
            <StatsRow name="First two thirds" s={r.in_sample} />
            <StatsRow name="Last third" s={r.out_of_sample} />
            {setups.map(([k, s]) => (
              <StatsRow key={k} name={k.replace(":", " · ")} s={s} />
            ))}
          </tbody>
        </table>
      </div>
      <p className="muted small">
        Exits:{" "}
        {Object.entries(r.exits)
          .map(([k, v]) => `${k} ${v}`)
          .join(", ") || "none"}
        . "Last third" is the honest check: a strategy that only works in the
        first part is probably fitted to noise.
      </p>
      {r.equity.length > 0 ? (
        <EquityChart points={r.equity} start={START_EQUITY} />
      ) : (
        <Empty>No trades in this period.</Empty>
      )}
      <h4>By month</h4>
      <div className="scroll">
        <table>
          <thead>{STATS_HEAD}</thead>
          <tbody>
            {Object.entries(r.by_month).map(([m, s]) => (
              <StatsRow key={m} name={m} s={s} />
            ))}
          </tbody>
        </table>
      </div>
      <h4>Trades (newest first, last 100)</h4>
      <div className="scroll">
        <table>
          <thead>
            <tr>
              <th>Entry</th>
              <th>Side</th>
              <th>Setup</th>
              <th>Entry price</th>
              <th>Exit price</th>
              <th>Exit</th>
              <th>R</th>
              <th>P&amp;L</th>
            </tr>
          </thead>
          <tbody>
            {r.trades
              .slice(-100)
              .reverse()
              .map((t, i) => (
                <tr key={i}>
                  <td className="small">
                    {time(new Date(t.entry_time * 1000).toISOString())}
                  </td>
                  <td>
                    {t.side === 1 ? (
                      <Badge kind="ok">long</Badge>
                    ) : (
                      <Badge kind="critical">short</Badge>
                    )}
                  </td>
                  <td>{t.setup}</td>
                  <td>{fmt(t.entry, 2)}</td>
                  <td>{fmt(t.exit, 2)}</td>
                  <td className="small">{t.reason}</td>
                  <td className={rCls(t.r)}>{t.r.toFixed(2)}</td>
                  <td className={rCls(t.pnl)}>{fmt(t.pnl, 2)}</td>
                </tr>
              ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

/** Run a backtest of a strategy's saved settings on the candles stored on the server. */
export function BacktestPanel({ strategies }: { strategies: Strategy[] }) {
  const testable = strategies.filter((s) => s.schema);
  const [strategy, setStrategy] = useState(testable[0]?.name ?? "");
  const current = testable.find((s) => s.name === strategy) ?? testable[0];
  const schema = current?.schema as unknown as StrategySchema | undefined;
  const savedSymbol = String(
    (current?.params as Record<string, unknown> | undefined)?.symbol ??
      schema?.defaults.symbol ??
      "",
  );
  const symbols = (
    schema?.fields.find((f) => f.key === "symbol")?.options ?? []
  ).map(String);
  const [symbol, setSymbol] = useState<string | null>(null);
  const [days, setDays] = useState(90);
  const [price, setPrice] = useState("mark");
  const [risk, setRisk] = useState("1");
  const [viewing, setViewing] = useState<string | null>(null);
  const [shown, setShown] = useState<Backtest | null>(null);
  const history = useQuery<Backtest[]>("/backtests");
  const a = useAction();

  // poll the selected run until it is finished
  useEffect(() => {
    if (!viewing) return;
    let stop = false;
    const tick = async () => {
      try {
        const bt = await get<Backtest>(`/backtests/${viewing}`);
        if (stop) return;
        setShown(bt);
        if (bt.status === "running") setTimeout(() => void tick(), 1500);
        else history.reload();
      } catch {
        /* shown as an empty result */
      }
    };
    void tick();
    return () => {
      stop = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [viewing]);

  const run = () =>
    a.run(async () => {
      try {
        const r = await post<{ id: string }>("/backtests", {
          strategy: current?.name,
          symbol: symbol ?? savedSymbol,
          days,
          price,
          risk_pct: Number(risk),
        });
        setShown(null);
        setViewing(r.id);
        history.reload();
      } catch (e) {
        if (e instanceof ApiError && e.status === 409)
          toast(
            "error",
            "A backtest is already running: wait for it to finish",
          );
        else throw e;
      }
    });

  if (!testable.length)
    return <Empty>No strategy can be backtested yet.</Empty>;
  const sel = shown && shown.id === viewing ? shown : null;
  return (
    <div className="backtest-panel">
      <div className="row wrap">
        <label>
          Strategy
          <select
            aria-label="Backtest strategy"
            value={current?.name}
            onChange={(e) => (setStrategy(e.target.value), setSymbol(null))}
          >
            {testable.map((s) => (
              <option key={s.name}>{s.name}</option>
            ))}
          </select>
        </label>
        <label>
          Symbol
          <select
            aria-label="Backtest symbol"
            value={symbol ?? savedSymbol}
            onChange={(e) => setSymbol(e.target.value)}
          >
            {symbols.map((s) => (
              <option key={s}>{s}</option>
            ))}
          </select>
        </label>
        <label>
          Period
          <select
            aria-label="Backtest period"
            value={days}
            onChange={(e) => setDays(Number(e.target.value))}
          >
            {(price === "bybit" ? BYBIT_DAYS : DAYS).map((d) => (
              <option key={d} value={d}>
                {d > 365 ? `last ${d / 365} years` : `last ${d} days`}
              </option>
            ))}
          </select>
        </label>
        <label>
          Prices
          <select
            aria-label="Backtest prices"
            value={price}
            onChange={(e) => {
              setPrice(e.target.value);
              if (e.target.value !== "bybit" && days > 365) setDays(365);
            }}
          >
            <option value="mark">mark price (recommended)</option>
            <option value="traded">traded price</option>
            <option value="bybit">Bybit history (years)</option>
          </select>
        </label>
        <label>
          Risk per trade %
          <input
            aria-label="Backtest risk"
            type="number"
            min={0.05}
            max={5}
            step={0.05}
            value={risk}
            onChange={(e) => setRisk(e.target.value)}
          />
        </label>
        <button
          className="primary"
          onClick={() => void run()}
          disabled={a.busy || sel?.status === "running"}
        >
          {sel?.status === "running" ? "Running…" : "Run backtest"}
        </button>
      </div>
      <p className="muted small">
        Uses {current?.name}'s saved settings (its Settings box above) on the 1m
        candles stored on this server, with Delta's fees plus GST and slippage.
        Places no orders. Testnet traded prices have unrealistic spikes; mark
        price is the honest test. Bybit history (BTC and gold only) is years of
        Bybit's own prices, checked against Delta's: load it on the server with
        bybit-load.
      </p>
      <ErrorText error={a.error ?? history.error} />
      {sel?.status === "running" && (
        <p data-testid="backtest-running">
          Running… this takes a few seconds to a minute.
        </p>
      )}
      {sel?.status === "failed" && (
        <p className="error">Backtest failed: {sel.error}</p>
      )}
      {sel?.status === "done" && <Result bt={sel} />}

      <h4>Previous runs</h4>
      {history.data?.length ? (
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>Started</th>
                <th>Strategy</th>
                <th>Symbol</th>
                <th>Period</th>
                <th>Trades</th>
                <th>Avg per trade</th>
                <th>Return</th>
                <th>Status</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {history.data.map((b) => (
                <tr key={b.id}>
                  <td className="small">{time(b.created_at)}</td>
                  <td>{b.strategy}</td>
                  <td>{b.request.symbol ?? "saved"}</td>
                  <td>
                    {b.request.days}d {b.request.price}
                  </td>
                  <td>{b.summary?.all?.trades ?? ""}</td>
                  <td className={rCls(b.summary?.all?.avg_r ?? 0)}>
                    {b.summary ? `${b.summary.all!.avg_r.toFixed(2)}R` : ""}
                  </td>
                  <td>{b.summary ? `${b.summary.all!.return_pct}%` : ""}</td>
                  <td>
                    {b.status === "done" ? (
                      <Badge kind="ok">done</Badge>
                    ) : b.status === "failed" ? (
                      <Badge kind="critical">failed</Badge>
                    ) : (
                      <Badge kind="info">running</Badge>
                    )}
                  </td>
                  <td>
                    <button
                      className="small"
                      onClick={() => setViewing(b.id)}
                      disabled={viewing === b.id}
                    >
                      View
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <Empty>No backtests yet.</Empty>
      )}
    </div>
  );
}
