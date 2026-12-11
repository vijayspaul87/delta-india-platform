import {
  CandlestickSeries,
  ColorType,
  LineSeries,
  LineStyle,
  createChart,
  createSeriesMarkers,
  type IChartApi,
  type IPriceLine,
  type ISeriesApi,
  type ISeriesMarkersPluginApi,
  type SeriesMarker,
  type Time,
  type UTCTimestamp,
} from "lightweight-charts";
import { useEffect, useMemo, useRef, useState } from "react";
import { get, qs, type AppConfig, type Candle, type Fill, type Order, type Position, type Product } from "../api";
import { baseResolution, bucketStart, mergeBase, RES_MIN } from "../chartTime";
import { IndicatorPanel } from "../components/IndicatorPanel";
import { Card, ErrorText } from "../components/ui";
import { decimalsOf, num } from "../format";
import { useQuery } from "../hooks";
import {
  CHART_BG,
  cleanSettings,
  computeBayes,
  STRATEGY_NAME,
  type BayesBar,
  warmupBars,
  type BayesResult,
  type BayesSettings,
} from "../indicator/bayes";
import { navigate } from "../router";
import { live } from "../stream";

const LIMIT = 3000; // the indicator needs ~1500 bars of history before it matches TradingView

export function toBar(c: Candle) {
  return {
    time: c.time as UTCTimestamp,
    open: Number(c.open),
    high: Number(c.high),
    low: Number(c.low),
    close: Number(c.close),
  };
}

/** Fill markers on the bar that contains each fill (entry/exit markers). */
export function fillMarkers(fills: Fill[], minutes: number): SeriesMarker<Time>[] {
  return [...fills]
    .sort((a, b) => a.ts.localeCompare(b.ts))
    .map((f) => {
      const t = bucketStart(Math.floor(new Date(f.ts).getTime() / 1000), minutes);
      const buy = f.side === "buy";
      return {
        time: t as UTCTimestamp,
        position: buy ? "belowBar" : "aboveBar",
        color: buy ? "#3fb68b" : "#ff5353",
        shape: buy ? "arrowUp" : "arrowDown",
        text: `${buy ? "B" : "S"} ${num(f.size)}@${num(f.price)}`,
      } as SeriesMarker<Time>;
    });
}

/** Indicator marks, as the Pine script plots them. */
export function indicatorMarkers(bars: Candle[], r: BayesResult, s: BayesSettings): SeriesMarker<Time>[] {
  const out: SeriesMarker<Time>[] = [];
  bars.forEach((b, i) => {
    const time = b.time as UTCTimestamp;
    if (s.show_raw && r.rawLong[i]) out.push({ time, position: "belowBar", shape: "circle", color: "#0fac16", size: 0.4 });
    if (s.show_raw && r.rawShort[i]) out.push({ time, position: "aboveBar", shape: "circle", color: "#c51212", size: 0.4 });
    if (s.show_filtered && r.longEntry[i])
      out.push({ time, position: "belowBar", shape: "arrowUp", color: "#0fac16", text: "LONG" });
    if (s.show_filtered && r.shortEntry[i])
      out.push({ time, position: "aboveBar", shape: "arrowDown", color: "#c51212", text: "SHORT" });
    // TP holds on every bar of a stall: mark where it starts
    if (s.show_tp && r.tpLong[i] && !r.tpLong[i - 1]) out.push({ time, position: "aboveBar", shape: "square", color: "#ff5d00", text: "TP" });
    if (s.show_tp && r.tpShort[i] && !r.tpShort[i - 1]) out.push({ time, position: "belowBar", shape: "square", color: "#2157f3", text: "TP" });
  });
  return out;
}

/** Put live updates into the bar list: replace the bar with the same start, append newer. */
export function mergeBars(bars: Candle[], incoming: Candle[]): Candle[] {
  let out = bars;
  for (const c of incoming) {
    const last = out.at(-1);
    if (!last || c.time > last.time) out = [...out, c];
    else {
      let i = out.length - 1;
      while (i >= 0 && out[i]!.time !== c.time) i--;
      if (i >= 0) out = [...out.slice(0, i), c, ...out.slice(i + 1)];
    }
  }
  return out;
}

const toBayes = (bars: Candle[]): BayesBar[] =>
  bars.map((c) => ({
    time: c.time,
    open: Number(c.open),
    high: Number(c.high),
    low: Number(c.low),
    close: Number(c.close),
    volume: Number(c.volume ?? 0),
  }));

/** The indicator for `bars`, computed in a Web Worker (in the page itself where workers are
 * missing, e.g. tests). Returns the result together with the bars it belongs to. */
function useIndicator(bars: Candle[] | undefined, settings: BayesSettings, enabled: boolean) {
  const [out, setOut] = useState<{ bars: Candle[]; settings: BayesSettings; result: BayesResult } | null>(null);
  const worker = useRef<Worker | null>(null);
  const seq = useRef(0);
  useEffect(() => {
    if (typeof Worker === "undefined") return;
    const w = new Worker(new URL("../indicator/worker.ts", import.meta.url), { type: "module" });
    worker.current = w;
    return () => {
      w.terminate();
      worker.current = null;
    };
  }, []);
  useEffect(() => {
    if (!enabled || !bars?.length) return;
    const id = ++seq.current;
    const input = toBayes(bars);
    const w = worker.current;
    if (!w) {
      void Promise.resolve().then(() => setOut({ bars, settings, result: computeBayes(input, settings) }));
      return;
    }
    const onMsg = (e: MessageEvent<{ id: number; result: BayesResult }>) => {
      if (e.data.id === id && id === seq.current) setOut({ bars, settings, result: e.data.result });
    };
    w.addEventListener("message", onMsg);
    w.postMessage({ id, bars: input, settings });
    return () => w.removeEventListener("message", onMsg);
  }, [bars, settings, enabled]);
  return enabled && out && bars && out.bars.length > 0 ? out : null;
}

const ZONE_COLORS = {
  bull: "rgba(33, 87, 243, 0.8)",
  bullBreak: "rgba(255, 17, 0, 0.8)",
  bear: "rgba(255, 93, 0, 0.8)",
  bearBreak: "rgba(12, 181, 26, 0.8)",
};

export function Charts({ cfg, symbol }: { cfg: AppConfig; symbol?: string }) {
  const sym = symbol ?? cfg.symbols[0] ?? "BTCUSD";
  const [res, setRes] = useState(cfg.resolutions.includes("7m") ? "7m" : (cfg.resolutions[0] ?? "1m"));
  const [mark, setMark] = useState(false);
  const [showInd, setShowInd] = useState(true);
  const minutes = RES_MIN[res] ?? 1;
  const base = baseResolution(res, cfg.stored_resolutions ?? cfg.resolutions) ?? res;
  const products = useQuery<Product[]>("/market/products");
  const product = products.data?.find((p) => p.symbol === sym);
  const candles = useQuery<Candle[]>(`/market/candles${qs({ symbol: sym, resolution: res, mark, limit: LIMIT })}`);
  const fills = useQuery<Fill[]>(`/fills${qs({ symbol: sym, limit: 500 })}`, { topics: ["fills"] });
  const orders = useQuery<Order[]>("/orders/open", { topics: ["orders"] });
  const positions = useQuery<Position[]>("/positions", { topics: ["positions"] });

  // indicator settings: saved on the server as a strategy, edited here
  const strategies = useQuery<{ name: string; params: Record<string, unknown> }[]>("/strategies");
  const saved = useMemo(
    () => cleanSettings(strategies.data?.find((x) => x.name === STRATEGY_NAME)?.params),
    [strategies.data],
  );
  const [edit, setEdit] = useState<{ base: BayesSettings; value: BayesSettings } | null>(null);
  const settings = edit && edit.base === saved ? edit.value : saved;

  // bars = REST candles plus live updates. Live ticks only move the last candle on the chart;
  // the bar list (and the indicator) is updated when a bar starts, or every 15 s at most.
  const [committed, setCommitted] = useState<{ from: Candle[]; bars: Candle[] } | null>(null);
  const bars = candles.data && committed?.from === candles.data ? committed.bars : candles.data;
  const ind = useIndicator(bars, settings, showInd);
  const view = ind ? ind.bars : bars; // what is drawn, aligned with the indicator's arrays
  const result = ind?.result ?? null;

  const box = useRef<HTMLDivElement>(null);
  const chart = useRef<IChartApi | null>(null);
  const series = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const markers = useRef<ISeriesMarkersPluginApi<Time> | null>(null);
  const lines = useRef<IPriceLine[]>([]);
  const zoneSeries = useRef<ISeriesApi<"Line">[]>([]);
  const loadedKey = useRef("");
  const latest = useRef<Candle[] | null>(null); // newest bars, including live ticks
  const drawnLast = useRef(0); // time of the last bar drawn with setData
  const lastCommit = useRef(0);

  // create the chart once
  useEffect(() => {
    if (!box.current) return;
    const c = createChart(box.current, {
      autoSize: true,
      layout: {
        background: { type: ColorType.Solid, color: CHART_BG },
        textColor: "#c9d1d9",
        // The logo injects an inline <style> (blocked by our CSP) and sends our hostname to
        // TradingView: attribution is shown as a plain link under the chart instead.
        attributionLogo: false,
      },
      grid: { vertLines: { color: "#1c232b" }, horzLines: { color: "#1c232b" } },
      timeScale: { timeVisible: true, secondsVisible: false, borderColor: "#2a323c" },
      rightPriceScale: { borderColor: "#2a323c" },
    });
    chart.current = c;
    series.current = c.addSeries(CandlestickSeries, {
      upColor: "#3fb68b",
      downColor: "#ff5353",
      borderVisible: false,
      wickUpColor: "#3fb68b",
      wickDownColor: "#ff5353",
    });
    markers.current = createSeriesMarkers(series.current, []);
    return () => {
      c.remove();
      chart.current = null;
      series.current = null;
      markers.current = null;
      lines.current = [];
      zoneSeries.current = [];
    };
  }, []);

  useEffect(() => {
    const d = decimalsOf(product?.tick_size);
    series.current?.applyOptions({ priceFormat: { type: "price", precision: d, minMove: num(product?.tick_size) ?? 0.01 } });
  }, [product?.tick_size]);

  // candles, coloured by the indicator's trend when enabled
  useEffect(() => {
    const s = series.current;
    if (!s || !view) return;
    const colour = result && settings.color_candles;
    s.setData(
      view.map((c, i) => {
        const b = toBar(c);
        const col = colour ? result.candleColor[i] : undefined;
        return col ? { ...b, color: col, borderColor: col, wickColor: col } : b;
      }),
    );
    drawnLast.current = view.at(-1)?.time ?? 0;
    // live ticks that arrived after this snapshot
    for (const c of latest.current ?? []) if (c.time >= drawnLast.current) s.update(toBar(c));
    const key = `${sym}|${res}|${mark}`;
    if (loadedKey.current !== key && view.length) {
      loadedKey.current = key;
      chart.current?.timeScale().scrollToRealTime();
    }
  }, [view, result, settings.color_candles, sym, res, mark]);

  // live updates: stored timeframes come straight from the stream; built ones (7m, ...) fold
  // each 1m candle into the current bar at once and re-read the newest bars every 30 s
  useEffect(() => {
    const from = candles.data;
    latest.current = from ?? null;
    if (mark || !from) return;
    const onBars = (next: Candle[]) => {
      const prev = latest.current ?? from;
      latest.current = next;
      const last = next.at(-1);
      if (last && last.time >= drawnLast.current) series.current?.update(toBar(last));
      const now = Date.now();
      if (next.length !== prev.length || now - lastCommit.current > 15_000) {
        lastCommit.current = now;
        setCommitted({ from, bars: next });
      }
    };
    const stop = live.watchCandles(sym, base, (d) => {
      if (typeof d.start_s !== "number") return;
      const ev = {
        time: d.start_s,
        open: String(d.open),
        high: String(d.high),
        low: String(d.low),
        close: String(d.close),
        volume: d.volume == null ? null : String(d.volume),
      };
      const cur = latest.current ?? from;
      onBars(base === res ? mergeBars(cur, [ev as Candle]) : mergeBase(cur, ev, minutes));
    });
    const refresh =
      base === res
        ? undefined
        : setInterval(() => {
            void get<Candle[]>(`/market/candles${qs({ symbol: sym, resolution: res, limit: 2 })}`).then(
              (c) => onBars(mergeBars(latest.current ?? from, c)),
              () => undefined,
            );
          }, 30_000);
    return () => {
      stop();
      if (refresh) clearInterval(refresh);
    };
  }, [sym, res, base, mark, minutes, candles.data]);

  useEffect(() => {
    const own = fills.data ? fillMarkers(fills.data, minutes) : [];
    const indMarks = result && view ? indicatorMarkers(view, result, settings) : [];
    const all = [...own, ...indMarks].sort((a, b) => (a.time as number) - (b.time as number));
    markers.current?.setMarkers(all);
  }, [fills.data, minutes, result, view, settings]);

  // order-block zones: top and bottom lines from the OB candle to the latest bar
  useEffect(() => {
    const c = chart.current;
    if (!c) return;
    zoneSeries.current.forEach((s) => c.removeSeries(s));
    zoneSeries.current = [];
    const lastTime = view?.at(-1)?.time;
    if (!result || !lastTime) return;
    for (const z of result.zones) {
      if (!Number.isFinite(z.loc) || !Number.isFinite(z.top) || !Number.isFinite(z.btm)) continue;
      const color = ZONE_COLORS[`${z.side}${z.breaker ? "Break" : ""}` as keyof typeof ZONE_COLORS];
      const from = Math.min(z.loc, lastTime);
      for (const price of [z.top, z.btm]) {
        const s = c.addSeries(LineSeries, {
          color,
          lineWidth: 1,
          priceLineVisible: false,
          lastValueVisible: false,
          crosshairMarkerVisible: false,
        });
        s.setData(
          from === lastTime
            ? [{ time: lastTime as UTCTimestamp, value: price }]
            : [
                { time: from as UTCTimestamp, value: price },
                { time: lastTime as UTCTimestamp, value: price },
              ],
        );
        zoneSeries.current.push(s);
      }
    }
  }, [result, view]);

  // order lines, entry and liquidation price
  useEffect(() => {
    const s = series.current;
    if (!s) return;
    lines.current.forEach((l) => s.removePriceLine(l));
    lines.current = [];
    const add = (price: number | null, color: string, title: string, style = LineStyle.Dashed) => {
      if (price === null) return;
      lines.current.push(s.createPriceLine({ price, color, title, lineWidth: 1, lineStyle: style, axisLabelVisible: true }));
    };
    for (const o of orders.data ?? []) {
      if (o.symbol !== sym) continue;
      const col = o.side === "buy" ? "#3fb68b" : "#ff5353";
      add(num(o.limit_price), col, `${o.side} ${num(o.unfilled_size)} limit`);
      add(num(o.stop_price), "#e3b341", `${o.side} ${num(o.unfilled_size)} trigger`, LineStyle.Dotted);
    }
    const p = positions.data?.find((x) => x.symbol === sym);
    if (p) {
      add(num(p.entry_price), "#58a6ff", `entry ${num(p.size)}`, LineStyle.Solid);
      add(num(p.liquidation_price), "#ff5353", "liquidation", LineStyle.LargeDashed);
    }
  }, [orders.data, positions.data, sym]);

  const need = warmupBars(settings);
  const have = bars?.length ?? 0;
  const t = result?.table;
  return (
    <Card title={`Chart · ${sym}`}>
      <div className="row">
        <select aria-label="Symbol" value={sym} onChange={(e) => navigate(`/charts/${encodeURIComponent(e.target.value)}`)}>
          {[...new Set([sym, ...cfg.symbols])].map((s) => (
            <option key={s}>{s}</option>
          ))}
        </select>
        <select aria-label="Resolution" value={res} onChange={(e) => setRes(e.target.value)}>
          {cfg.resolutions.map((r) => (
            <option key={r}>{r}</option>
          ))}
        </select>
        {cfg.mark_candles && (
          <label className="check">
            <input type="checkbox" checked={mark} onChange={(e) => setMark(e.target.checked)} /> Mark price
          </label>
        )}
        <label className="check">
          <input type="checkbox" checked={showInd} onChange={(e) => setShowInd(e.target.checked)} /> Bayesian + OB
        </label>
      </div>
      {showInd && (
        <IndicatorPanel
          value={settings}
          saved={saved}
          onChange={(value) => setEdit({ base: saved, value })}
          onSaved={() => strategies.reload()}
        />
      )}
      <ErrorText error={candles.error} />
      {candles.data && candles.data.length === 0 && (
        <p className="muted">No candles stored for {sym} yet. Only MD_SYMBOLS are recorded.</p>
      )}
      {showInd && have > 0 && have < need && (
        <p className="warn small" data-testid="indicator-warmup">
          Only {have} bars of {res} history: the indicator needs about {need} before its signals match TradingView. Older
          signals here may differ. More history: backfill 1m candles (README, "Market Data agent").
        </p>
      )}
      <div className="chart-wrap">
        <div className="chart" ref={box} data-testid="chart" />
        {showInd && t && (
          <div className="indicator-table" data-testid="indicator-table">
            <div>
              Probability of up trend:{" "}
              <b className={t.posterior > 0.5 ? "pos" : "neg"}>{(t.posterior * 100).toFixed(1)}%</b>
            </div>
            <table>
              <thead>
                <tr>
                  <th>MA</th>
                  <th>Slow</th>
                  <th>Fast</th>
                </tr>
              </thead>
              <tbody>
                {t.rows.map(([name, s, f]) => (
                  <tr key={name}>
                    <td>{name}</td>
                    <td>{Number.isFinite(s) ? s.toFixed(2) : "—"}</td>
                    <td>{Number.isFinite(f) ? f.toFixed(2) : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
      <p className="muted small">
        Markers: your fills (B/S); indicator LONG/SHORT (filtered), dots (raw threshold crosses), TP (order-block take-profit).
        Lines: open orders (dashed = limit, dotted = trigger), position entry and liquidation, order-block zones.{" "}
        <a href="https://www.tradingview.com/" target="_blank" rel="noopener noreferrer">
          Charts by TradingView
        </a>
      </p>
    </Card>
  );
}
