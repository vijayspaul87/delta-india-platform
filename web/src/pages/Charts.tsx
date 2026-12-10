import {
  CandlestickSeries,
  ColorType,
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
import { useEffect, useRef, useState } from "react";
import { qs, type AppConfig, type Candle, type Fill, type Order, type Position, type Product } from "../api";
import { Card, ErrorText } from "../components/ui";
import { decimalsOf, num } from "../format";
import { useQuery } from "../hooks";
import { navigate } from "../router";
import { live } from "../stream";

const RES_S: Record<string, number> = {
  "1m": 60, "3m": 180, "5m": 300, "15m": 900, "30m": 1800,
  "1h": 3600, "2h": 7200, "4h": 14400, "6h": 21600, "1d": 86400, "1w": 604800,
}; // prettier-ignore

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
export function fillMarkers(fills: Fill[], resolutionS: number): SeriesMarker<Time>[] {
  return [...fills]
    .sort((a, b) => a.ts.localeCompare(b.ts))
    .map((f) => {
      const t = Math.floor(new Date(f.ts).getTime() / 1000 / resolutionS) * resolutionS;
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

export function Charts({ cfg, symbol }: { cfg: AppConfig; symbol?: string }) {
  const sym = symbol ?? cfg.symbols[0] ?? "BTCUSD";
  const [res, setRes] = useState(cfg.resolutions[0] ?? "1m");
  const [mark, setMark] = useState(false);
  const products = useQuery<Product[]>("/market/products");
  const product = products.data?.find((p) => p.symbol === sym);
  const candles = useQuery<Candle[]>(`/market/candles${qs({ symbol: sym, resolution: res, mark, limit: 1000 })}`);
  const fills = useQuery<Fill[]>(`/fills${qs({ symbol: sym, limit: 500 })}`, { topics: ["fills"] });
  const orders = useQuery<Order[]>("/orders/open", { topics: ["orders"] });
  const positions = useQuery<Position[]>("/positions", { topics: ["positions"] });

  const box = useRef<HTMLDivElement>(null);
  const chart = useRef<IChartApi | null>(null);
  const series = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const markers = useRef<ISeriesMarkersPluginApi<Time> | null>(null);
  const lines = useRef<IPriceLine[]>([]);

  // create the chart once
  useEffect(() => {
    if (!box.current) return;
    const c = createChart(box.current, {
      autoSize: true,
      layout: {
        background: { type: ColorType.Solid, color: "#0f1419" },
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
    };
  }, []);

  useEffect(() => {
    const d = decimalsOf(product?.tick_size);
    series.current?.applyOptions({ priceFormat: { type: "price", precision: d, minMove: num(product?.tick_size) ?? 0.01 } });
  }, [product?.tick_size]);

  useEffect(() => {
    if (!series.current || !candles.data) return;
    series.current.setData(candles.data.map(toBar));
    chart.current?.timeScale().scrollToRealTime();
  }, [candles.data]);

  // live candle updates for this symbol/resolution
  useEffect(() => {
    if (mark) return;
    return live.watchCandles(sym, res, (d) => {
      const s = series.current;
      if (!s || typeof d.start_s !== "number") return;
      const last = s.data().at(-1);
      if (last && (last.time as number) > d.start_s) return; // older than what we show
      s.update({
        time: d.start_s as UTCTimestamp,
        open: Number(d.open),
        high: Number(d.high),
        low: Number(d.low),
        close: Number(d.close),
      });
    });
  }, [sym, res, mark]);

  useEffect(() => {
    markers.current?.setMarkers(fills.data ? fillMarkers(fills.data, RES_S[res] ?? 60) : []);
  }, [fills.data, res]);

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
      </div>
      <ErrorText error={candles.error} />
      {candles.data && candles.data.length === 0 && (
        <p className="muted">
          No stored candles for {sym} {res}. Only MD_SYMBOLS × MD_CANDLE_RESOLUTIONS are recorded.
        </p>
      )}
      <div className="chart" ref={box} data-testid="chart" />
      <p className="muted small">
        Markers: your fills (B/S). Lines: open orders (dashed = limit, dotted = trigger), position entry and liquidation.{" "}
        <a href="https://www.tradingview.com/" target="_blank" rel="noopener noreferrer">
          Charts by TradingView
        </a>
      </p>
    </Card>
  );
}
