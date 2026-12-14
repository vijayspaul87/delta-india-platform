import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { CandlestickSeries, ColorType, LineSeries, LineStyle, createChart, createSeriesMarkers, } from "lightweight-charts";
import { useEffect, useMemo, useRef, useState } from "react";
import { get, patch, qs, } from "../api";
import { baseResolution, bucketStart, mergeBase, RES_MIN } from "../chartTime";
import { IndicatorPanel } from "../components/IndicatorPanel";
import { BandsPrimitive, bandFor } from "../indicator/bands";
import { chartColors, getTheme, useTheme } from "../theme";
import { DRAW_COLORS, DrawingsPrimitive, loadDrawings, saveDrawings, } from "../indicator/drawings";
import { RSI_COLORS, RSI_HIGH, RSI_LOW, RsiZonesPrimitive, rsiState, rsiZone, } from "../indicator/rsiZones";
import { TradeLinesPrimitive, tradeOverlay, } from "../indicator/trades";
import { EMAS, RSI_LEN, ema, loadStudies, rsi, saveStudies, } from "../indicator/studies";
import { Card, Dropdown, ErrorText } from "../components/ui";
import { decimalsOf, num } from "../format";
import { useQuery } from "../hooks";
import { cleanSettings, computeBayes, STRATEGY_NAME, warmupBars, } from "../indicator/bayes";
import { navigate } from "../router";
import { lineAt, orderLines, roundToTick, } from "../orderLines";
import { toast } from "../components/ui";
import { live } from "../stream";
const LIMIT = 3000; // the indicator needs ~1500 bars of history before it matches TradingView
export function toBar(c) {
    return {
        time: c.time,
        open: Number(c.open),
        high: Number(c.high),
        low: Number(c.low),
        close: Number(c.close),
    };
}
const TOOL_LABEL = {
    cursor: "Select",
    trend: "Trend line",
    hline: "Horizontal line",
    box: "Box",
};
const TOOL_GLYPH = {
    cursor: "↖",
    trend: "╱",
    hline: "—",
    box: "▭",
};
const OWN_KEY = "ta.chart.own";
function loadOwnMode() {
    try {
        const v = localStorage.getItem(OWN_KEY);
        if (v === "trades" || v === "fills" || v === "off")
            return v;
    }
    catch {
        /* storage blocked */
    }
    return "trades";
}
/** Fill markers: all buys (or sells) on the same bar become one marker with the total size
 * and average price, so a burst of fills does not stack into an unreadable column. */
export function fillMarkers(fills, minutes) {
    const groups = new Map();
    for (const f of fills) {
        const time = bucketStart(Math.floor(new Date(f.ts).getTime() / 1000), minutes);
        const buy = f.side === "buy";
        const size = num(f.size) ?? 0;
        const key = `${time}|${buy}`;
        const g = groups.get(key) ?? { time, buy, size: 0, cost: 0, n: 0 };
        g.size += size;
        g.cost += size * (num(f.price) ?? 0);
        g.n += 1;
        groups.set(key, g);
    }
    return [...groups.values()]
        .sort((a, b) => a.time - b.time || Number(b.buy) - Number(a.buy))
        .map((g) => {
        const avg = g.size ? g.cost / g.size : 0;
        const text = `${g.buy ? "B" : "S"} ${g.size}@${Math.round(avg * 10) / 10}${g.n > 1 ? ` (${g.n} fills)` : ""}`;
        return {
            time: g.time,
            position: g.buy ? "belowBar" : "aboveBar",
            color: g.buy ? "#3fb68b" : "#ff5353",
            shape: g.buy ? "arrowUp" : "arrowDown",
            text,
        };
    });
}
/** Indicator marks, as the Pine script plots them. */
export function indicatorMarkers(bars, r, s) {
    const out = [];
    bars.forEach((b, i) => {
        const time = b.time;
        if (s.show_raw && r.rawLong[i])
            out.push({
                time,
                position: "belowBar",
                shape: "circle",
                color: "#0fac16",
                size: 0.4,
            });
        if (s.show_raw && r.rawShort[i])
            out.push({
                time,
                position: "aboveBar",
                shape: "circle",
                color: "#c51212",
                size: 0.4,
            });
        if (s.show_filtered && r.longEntry[i])
            out.push({
                time,
                position: "belowBar",
                shape: "arrowUp",
                color: "#0fac16",
                text: "LONG",
            });
        if (s.show_filtered && r.shortEntry[i])
            out.push({
                time,
                position: "aboveBar",
                shape: "arrowDown",
                color: "#c51212",
                text: "SHORT",
            });
        // TP holds on every bar of a stall: mark where it starts
        if (s.show_tp && r.tpLong[i] && !r.tpLong[i - 1])
            out.push({
                time,
                position: "aboveBar",
                shape: "square",
                color: "#ff5d00",
                text: "TP",
            });
        if (s.show_tp && r.tpShort[i] && !r.tpShort[i - 1])
            out.push({
                time,
                position: "belowBar",
                shape: "square",
                color: "#2157f3",
                text: "TP",
            });
    });
    return out;
}
/** Put live updates into the bar list: replace the bar with the same start, append newer. */
export function mergeBars(bars, incoming) {
    let out = bars;
    for (const c of incoming) {
        const last = out.at(-1);
        if (!last || c.time > last.time)
            out = [...out, c];
        else {
            let i = out.length - 1;
            while (i >= 0 && out[i].time !== c.time)
                i--;
            if (i >= 0)
                out = [...out.slice(0, i), c, ...out.slice(i + 1)];
        }
    }
    return out;
}
const toBayes = (bars) => bars.map((c) => ({
    time: c.time,
    open: Number(c.open),
    high: Number(c.high),
    low: Number(c.low),
    close: Number(c.close),
    volume: Number(c.volume ?? 0),
}));
/** The indicator for `bars`, computed in a Web Worker (in the page itself where workers are
 * missing, e.g. tests). Returns the result together with the bars it belongs to. */
function useIndicator(bars, settings, enabled, bg) {
    const [out, setOut] = useState(null);
    const worker = useRef(null);
    const seq = useRef(0);
    useEffect(() => {
        if (typeof Worker === "undefined")
            return;
        const w = new Worker(new URL("../indicator/worker.ts", import.meta.url), {
            type: "module",
        });
        worker.current = w;
        return () => {
            w.terminate();
            worker.current = null;
        };
    }, []);
    useEffect(() => {
        if (!enabled || !bars?.length)
            return;
        const id = ++seq.current;
        const input = toBayes(bars);
        const w = worker.current;
        if (!w) {
            void Promise.resolve().then(() => setOut({ bars, settings, result: computeBayes(input, settings, bg) }));
            return;
        }
        const onMsg = (e) => {
            if (e.data.id === id && id === seq.current)
                setOut({ bars, settings, result: e.data.result });
        };
        w.addEventListener("message", onMsg);
        w.postMessage({ id, bars: input, settings, bg });
        return () => w.removeEventListener("message", onMsg);
    }, [bars, settings, enabled, bg]);
    return enabled && out && bars && out.bars.length > 0 ? out : null;
}
/** Put a dragged order line back where the order is. */
const putBack = (m) => m.line.applyOptions({ price: m.spec.price, title: `${m.spec.title} ⇅` });
/** The chart. `embedded` (the Trade screen): no card title and no symbol picker of its own,
 * the screen around it chooses the symbol. */
export function Charts({ cfg, symbol, embedded = false, }) {
    const sym = symbol ?? cfg.symbols[0] ?? "BTCUSD";
    // full-screen chart (phones: the chart gets the whole screen; Escape or ✕ closes)
    const [full, setFull] = useState(false);
    useEffect(() => {
        if (!full)
            return;
        const onKey = (e) => e.key === "Escape" && setFull(false);
        window.addEventListener("keydown", onKey);
        return () => window.removeEventListener("keydown", onKey);
    }, [full]);
    const [res, setRes] = useState(cfg.resolutions.includes("7m") ? "7m" : (cfg.resolutions[0] ?? "1m"));
    const [mark, setMark] = useState(false);
    const [showInd, setShowInd] = useState(true);
    const [own, setOwnState] = useState(loadOwnMode);
    const setOwn = (m) => {
        setOwnState(m);
        try {
            localStorage.setItem(OWN_KEY, m);
        }
        catch {
            /* storage blocked */
        }
    };
    const [studies, setStudiesState] = useState(loadStudies);
    const setStudies = (p) => {
        setStudiesState(p);
        saveStudies(p);
    };
    const minutes = RES_MIN[res] ?? 1;
    const base = baseResolution(res, cfg.stored_resolutions ?? cfg.resolutions) ?? res;
    const products = useQuery("/market/products");
    const product = products.data?.find((p) => p.symbol === sym);
    const candles = useQuery(`/market/candles${qs({ symbol: sym, resolution: res, mark, limit: LIMIT })}`);
    const fills = useQuery(own === "fills" ? `/fills${qs({ symbol: sym, limit: 500 })}` : null, {
        topics: ["fills"],
    });
    const trades = useQuery(own === "trades" ? `/journal${qs({ symbol: sym, limit: 200 })}` : null, {
        topics: ["fills"],
    });
    const orders = useQuery("/orders/open", {
        topics: ["orders"],
        pollMs: 15_000, // as the Orders page: also when a live order event is missed
    });
    const positions = useQuery("/positions", {
        topics: ["positions"],
    });
    // indicator settings: saved on the server as a strategy, edited here
    const strategies = useQuery("/strategies");
    const saved = useMemo(() => cleanSettings(strategies.data?.find((x) => x.name === STRATEGY_NAME)?.params), [strategies.data]);
    const [edit, setEdit] = useState(null);
    const settings = edit && edit.base === saved ? edit.value : saved;
    // bars = REST candles plus live updates. Live ticks only move the last candle on the chart;
    // the bar list (and the indicator) is updated when a bar starts, or every 15 s at most.
    const [committed, setCommitted] = useState(null);
    const bars = candles.data && committed?.from === candles.data
        ? committed.bars
        : candles.data;
    const theme = useTheme();
    const colors = chartColors(theme);
    const ind = useIndicator(bars, settings, showInd, colors.bg);
    const view = ind ? ind.bars : bars; // what is drawn, aligned with the indicator's arrays
    const result = ind?.result ?? null;
    const lastRsi = useMemo(() => {
        if (!view?.length)
            return null;
        const v = rsi(view.map((b) => Number(b.close)));
        const x = v[v.length - 1];
        return x !== undefined && Number.isFinite(x) ? x : null;
    }, [view]);
    const box = useRef(null);
    const chart = useRef(null);
    const series = useRef(null);
    const markers = useRef(null);
    const lines = useRef([]);
    // order lines that can be dragged to modify the order, with their chart line
    const specLines = useRef([]);
    const [move, setMove] = useState(null);
    const [moving, setMoving] = useState(false);
    const bands = useRef(new BandsPrimitive());
    const tradeLines = useRef(new TradeLinesPrimitive());
    const rsiZones = useRef(new RsiZonesPrimitive());
    const drawPrim = useRef(new DrawingsPrimitive());
    // drawings: per symbol, saved in this browser
    const [tool, setTool] = useState("cursor");
    const [drawColor, setDrawColor] = useState(DRAW_COLORS[0]);
    const [drawState, setDrawState] = useState(() => ({
        sym,
        items: loadDrawings(sym),
    }));
    const drawings = useMemo(() => (drawState.sym === sym ? drawState.items : loadDrawings(sym)), [drawState, sym]);
    const setDrawings = (items) => {
        setDrawState({ sym, items });
        saveDrawings(sym, items);
    };
    const [selected, setSelected] = useState(null);
    const [pending, setPending] = useState(null);
    const emaSeries = useRef(new Map());
    const rsiSeries = useRef(null);
    const loadedKey = useRef("");
    const latest = useRef(null); // newest bars, including live ticks
    const drawnLast = useRef(0); // time of the last bar drawn with setData
    const lastCommit = useRef(0);
    // colours follow the light / dark theme
    useEffect(() => {
        const c = chart.current;
        if (!c)
            return;
        c.applyOptions({
            layout: {
                background: { type: ColorType.Solid, color: colors.bg },
                textColor: colors.text,
            },
            grid: {
                vertLines: { color: colors.grid },
                horzLines: { color: colors.grid },
            },
            timeScale: { borderColor: colors.border },
            rightPriceScale: { borderColor: colors.border },
        });
        series.current?.applyOptions({
            upColor: colors.up,
            downColor: colors.down,
            wickUpColor: colors.up,
            wickDownColor: colors.down,
        });
    }, [colors]);
    // create the chart once
    useEffect(() => {
        if (!box.current)
            return;
        const c = createChart(box.current, {
            autoSize: true,
            layout: {
                background: {
                    type: ColorType.Solid,
                    color: chartColors(getTheme()).bg,
                },
                textColor: chartColors(getTheme()).text,
                // The logo injects an inline <style> (blocked by our CSP) and sends our hostname to
                // TradingView: attribution is shown as a plain link under the chart instead.
                attributionLogo: false,
            },
            grid: {
                vertLines: { color: chartColors(getTheme()).grid },
                horzLines: { color: chartColors(getTheme()).grid },
            },
            timeScale: {
                timeVisible: true,
                secondsVisible: false,
                borderColor: chartColors(getTheme()).border,
            },
            rightPriceScale: { borderColor: chartColors(getTheme()).border },
        });
        chart.current = c;
        series.current = c.addSeries(CandlestickSeries, {
            upColor: chartColors(getTheme()).up,
            downColor: chartColors(getTheme()).down,
            borderVisible: false,
            wickUpColor: chartColors(getTheme()).up,
            wickDownColor: chartColors(getTheme()).down,
        });
        markers.current = createSeriesMarkers(series.current, []);
        series.current.attachPrimitive(bands.current);
        series.current.attachPrimitive(tradeLines.current);
        series.current.attachPrimitive(drawPrim.current);
        for (const e of EMAS) {
            emaSeries.current.set(e.len, c.addSeries(LineSeries, {
                color: e.color,
                lineWidth: 1,
                priceLineVisible: false,
                lastValueVisible: false,
                crosshairMarkerVisible: false,
                title: `EMA ${e.len}`,
            }));
        }
        // RSI in its own pane under the price: fixed 0-100 scale, shaded zones, coloured line
        const r = c.addSeries(LineSeries, {
            color: RSI_COLORS.mid,
            lineWidth: 2,
            priceLineVisible: false,
            title: `RSI ${RSI_LEN}`,
            autoscaleInfoProvider: () => ({
                priceRange: { minValue: 0, maxValue: 100 },
            }),
        }, 1);
        r.createPriceLine({
            price: RSI_HIGH,
            color: RSI_COLORS.ob,
            lineWidth: 1,
            lineStyle: LineStyle.Dashed,
            axisLabelVisible: true,
            title: "overbought",
        });
        r.createPriceLine({
            price: 50,
            color: "#5c6776",
            lineWidth: 1,
            lineStyle: LineStyle.Dotted,
            axisLabelVisible: false,
            title: "",
        });
        r.createPriceLine({
            price: RSI_LOW,
            color: RSI_COLORS.os,
            lineWidth: 1,
            lineStyle: LineStyle.Dashed,
            axisLabelVisible: true,
            title: "oversold",
        });
        r.attachPrimitive(rsiZones.current);
        r.priceScale().applyOptions({ scaleMargins: { top: 0.06, bottom: 0.06 } });
        rsiSeries.current = r;
        const panes = c.panes();
        panes[0]?.setStretchFactor(3);
        panes[1]?.setStretchFactor(1);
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
        series.current?.applyOptions({
            priceFormat: {
                type: "price",
                precision: d,
                minMove: num(product?.tick_size) ?? 0.01,
            },
        });
    }, [product?.tick_size]);
    // candles, coloured by the indicator's trend when enabled
    useEffect(() => {
        const s = series.current;
        if (!s || !view)
            return;
        const colour = result && settings.color_candles;
        s.setData(view.map((c, i) => {
            const b = toBar(c);
            const col = colour ? result.candleColor[i] : undefined;
            return col ? { ...b, color: col, borderColor: col, wickColor: col } : b;
        }));
        drawnLast.current = view.at(-1)?.time ?? 0;
        // live ticks that arrived after this snapshot
        for (const c of latest.current ?? [])
            if (c.time >= drawnLast.current)
                s.update(toBar(c));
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
        if (mark || !from)
            return;
        const onBars = (next) => {
            const prev = latest.current ?? from;
            latest.current = next;
            const last = next.at(-1);
            if (last && last.time >= drawnLast.current)
                series.current?.update(toBar(last));
            const now = Date.now();
            if (next.length !== prev.length || now - lastCommit.current > 15_000) {
                lastCommit.current = now;
                setCommitted({ from, bars: next });
            }
        };
        const stop = live.watchCandles(sym, base, (d) => {
            if (typeof d.start_s !== "number")
                return;
            const ev = {
                time: d.start_s,
                open: String(d.open),
                high: String(d.high),
                low: String(d.low),
                close: String(d.close),
                volume: d.volume == null ? null : String(d.volume),
            };
            const cur = latest.current ?? from;
            onBars(base === res
                ? mergeBars(cur, [ev])
                : mergeBase(cur, ev, minutes));
        });
        const refresh = base === res
            ? undefined
            : setInterval(() => {
                void get(`/market/candles${qs({ symbol: sym, resolution: res, limit: 2 })}`).then((c) => onBars(mergeBars(latest.current ?? from, c)), () => undefined);
            }, 30_000);
        return () => {
            stop();
            if (refresh)
                clearInterval(refresh);
        };
    }, [sym, res, base, mark, minutes, candles.data]);
    useEffect(() => {
        const overlay = own === "trades" && trades.data
            ? tradeOverlay(trades.data, minutes)
            : null;
        const mine = own === "fills" && fills.data
            ? fillMarkers(fills.data, minutes)
            : (overlay?.markers ?? []);
        tradeLines.current.setSegments(overlay?.segments ?? []);
        const indMarks = result && view ? indicatorMarkers(view, result, settings) : [];
        const all = [...mine, ...indMarks].sort((a, b) => a.time - b.time);
        markers.current?.setMarkers(all);
    }, [own, fills.data, trades.data, minutes, result, view, settings]);
    // EMAs on the price, RSI in the pane below
    useEffect(() => {
        const c = chart.current;
        if (!c || !view)
            return;
        const close = view.map((b) => Number(b.close));
        const pts = (vals) => view.flatMap((b, i) => Number.isFinite(vals[i])
            ? [{ time: b.time, value: vals[i] }]
            : []);
        for (const e of EMAS) {
            const s = emaSeries.current.get(e.len);
            if (!s)
                continue;
            const on = studies.ema[e.len] ?? true;
            s.applyOptions({ visible: on });
            s.setData(on ? pts(ema(close, e.len)) : []);
        }
        const r = rsiSeries.current;
        if (r) {
            const data = studies.rsi ? pts(rsi(close)) : [];
            r.setData(data.map((p) => ({ ...p, color: RSI_COLORS[rsiZone(p.value)] })));
            rsiZones.current.setPoints(data.map((p) => ({ time: p.time, value: p.value })));
            c.panes()[1]?.setVisible(studies.rsi);
        }
    }, [view, studies]);
    // order-block zones as filled bands from the OB candle to the right edge
    useEffect(() => {
        bands.current.setBands((result?.zones ?? [])
            .filter((z) => Number.isFinite(z.loc) &&
            Number.isFinite(z.top) &&
            Number.isFinite(z.btm))
            .map(bandFor));
    }, [result]);
    // order lines, entry and liquidation price
    useEffect(() => {
        const s = series.current;
        if (!s)
            return;
        lines.current.forEach((l) => s.removePriceLine(l));
        lines.current = [];
        specLines.current = [];
        const add = (price, color, title, style = LineStyle.Dashed) => {
            if (price === null)
                return;
            lines.current.push(s.createPriceLine({
                price,
                color,
                title,
                lineWidth: 1,
                lineStyle: style,
                axisLabelVisible: true,
            }));
        };
        const orderList = (orders.data ?? []);
        for (const spec of orderLines(orderList, sym)) {
            const line = s.createPriceLine({
                price: spec.price,
                color: spec.color,
                title: spec.drag ? `${spec.title} ⇅` : spec.title,
                lineWidth: spec.drag ? 2 : 1,
                lineStyle: spec.dashed === "dot"
                    ? LineStyle.Dotted
                    : spec.dashed === "dash"
                        ? LineStyle.Dashed
                        : LineStyle.Solid,
                axisLabelVisible: true,
            });
            lines.current.push(line);
            specLines.current.push({ spec, line });
        }
        const p = positions.data?.find((x) => x.symbol === sym);
        if (p) {
            add(num(p.entry_price), "#58a6ff", `entry ${num(p.size)}`, LineStyle.Solid);
            add(num(p.liquidation_price), "#ff5353", "liquidation", LineStyle.LargeDashed);
        }
    }, [orders.data, positions.data, sym]);
    // Drag an order line (limit, SL, TP) to modify the order (Modify -> Risk -> Execution).
    // Mouse: modified on release. Touch: a Move / Cancel bar first (no accidental moves).
    const doMove = async (m) => {
        if (!m.spec.drag)
            return;
        const { orderId, symbol, field, label } = m.spec.drag;
        setMoving(true);
        try {
            const r = await patch(`/orders/${orderId}?wait_s=8`, {
                symbol,
                [field]: String(m.to),
            });
            if (r.status === "done")
                toast("ok", `${label} moved to ${m.to}`);
            else {
                toast("error", `${label} not moved: ${r.reject_reason ?? r.error ?? r.status}`);
                putBack(m);
            }
        }
        catch (err) {
            toast("error", `${label} not moved: ${err.message}`);
            putBack(m);
        }
        finally {
            setMoving(false);
            setMove(null);
            orders.reload();
        }
    };
    const doMoveRef = useRef(doMove);
    useEffect(() => {
        doMoveRef.current = doMove;
    });
    useEffect(() => {
        const el = box.current;
        if (!el)
            return;
        let drag = null;
        const local = (e) => e.clientY - el.getBoundingClientRect().top;
        const toY = (p) => series.current?.priceToCoordinate(p) ?? null;
        const tick = num(product?.tick_size);
        // read-only helper for tests: where a price is on the chart (px from the top)
        el.priceToY = toY;
        const grab = (y) => {
            const spec = lineAt(specLines.current.map((x) => x.spec), y, toY);
            return spec ? (specLines.current.find((x) => x.spec === spec) ?? null) : null;
        };
        const onDown = (e) => {
            if (tool !== "cursor" || move || moving)
                return;
            const hit = grab(local(e));
            if (!hit)
                return;
            e.stopPropagation(); // not a pan, not a drawing click
            e.preventDefault();
            el.setPointerCapture(e.pointerId);
            drag = { ...hit, to: hit.spec.price };
            chart.current?.applyOptions({ handleScroll: false, handleScale: false });
        };
        const onMove = (e) => {
            if (!drag) {
                if (tool === "cursor")
                    el.style.cursor = grab(local(e)) ? "ns-resize" : "";
                return;
            }
            e.stopPropagation();
            const p = series.current?.coordinateToPrice(local(e));
            if (p === null || p === undefined)
                return;
            drag.to = roundToTick(p, tick);
            drag.line.applyOptions({ price: drag.to, title: `${drag.spec.drag.label} → ${drag.to}` });
        };
        const onUp = (e) => {
            if (!drag)
                return;
            e.stopPropagation();
            chart.current?.applyOptions({ handleScroll: true, handleScale: true });
            const d = drag;
            drag = null;
            if (d.to === d.spec.price)
                return putBack(d);
            if (e.pointerType === "touch")
                setMove(d);
            else
                void doMoveRef.current(d);
        };
        el.addEventListener("pointerdown", onDown, true);
        el.addEventListener("pointermove", onMove, true);
        el.addEventListener("pointerup", onUp, true);
        return () => {
            el.removeEventListener("pointerdown", onDown, true);
            el.removeEventListener("pointermove", onMove, true);
            el.removeEventListener("pointerup", onUp, true);
        };
    }, [tool, move, moving, product?.tick_size]);
    const need = warmupBars(settings);
    const have = bars?.length ?? 0;
    const t = result?.table;
    // drawings: bars for time mapping, what to paint, clicks, preview and keys
    useEffect(() => {
        drawPrim.current.setBars((view ?? []).map((b) => b.time), minutes * 60);
    }, [view, minutes]);
    useEffect(() => {
        drawPrim.current.set(drawings, null, selected);
    }, [drawings, selected]);
    useEffect(() => {
        const c = chart.current;
        if (!c)
            return;
        const prim = drawPrim.current;
        const el = box.current;
        if (!el)
            return;
        // Native pointer events: the chart's own click event skips empty space (left of the
        // first candle, right of the last), where trend lines often end.
        const local = (e) => {
            const r = el.getBoundingClientRect();
            const x = e.clientX - r.left;
            const y = e.clientY - r.top;
            const paneH = c.panes()[0]?.getHeight() ?? r.height;
            const plotW = c.timeScale().width();
            return x >= 0 && x <= plotW && y >= 0 && y <= paneH ? { x, y } : null;
        };
        let down = null;
        const onDown = (e) => {
            down = { x: e.clientX, y: e.clientY };
        };
        const onUp = (e) => {
            if (!down || Math.hypot(e.clientX - down.x, e.clientY - down.y) > 4)
                return; // a drag pans
            down = null;
            const pt = local(e);
            if (!pt)
                return;
            const { x, y } = pt;
            if (tool === "cursor") {
                setSelected(prim.hit(x, y));
                return;
            }
            const at = prim.toAnchor(x, y);
            if (!at)
                return;
            const id = `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
            if (tool === "hline") {
                setDrawings([
                    ...drawings,
                    { id, kind: "hline", a: at, color: drawColor },
                ]);
                setSelected(id);
                setTool("cursor");
            }
            else if (!pending) {
                setPending(at);
            }
            else {
                setDrawings([
                    ...drawings,
                    { id, kind: tool, a: pending, b: at, color: drawColor },
                ]);
                setSelected(id);
                setPending(null);
                setTool("cursor");
            }
        };
        // live preview of the second point, painted without re-rendering the page
        const onMove = (e) => {
            if (!pending || tool === "cursor" || tool === "hline")
                return;
            const pt = local(e);
            const at = pt && prim.toAnchor(pt.x, pt.y);
            if (at)
                prim.set(drawings, { id: "draft", kind: tool, a: pending, b: at, color: drawColor }, selected);
        };
        el.addEventListener("pointerdown", onDown);
        el.addEventListener("pointerup", onUp);
        el.addEventListener("pointermove", onMove);
        return () => {
            el.removeEventListener("pointerdown", onDown);
            el.removeEventListener("pointerup", onUp);
            el.removeEventListener("pointermove", onMove);
        };
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [tool, pending, drawings, drawColor, selected, sym]);
    useEffect(() => {
        const onKey = (e) => {
            const el = e.target;
            if (el &&
                (el.tagName === "INPUT" ||
                    el.tagName === "TEXTAREA" ||
                    el.tagName === "SELECT"))
                return;
            if (e.key === "Escape") {
                setPending(null);
                setTool("cursor");
                setSelected(null);
            }
            else if ((e.key === "Delete" || e.key === "Backspace") && selected) {
                setDrawings(drawings.filter((d) => d.id !== selected));
                setSelected(null);
            }
        };
        window.addEventListener("keydown", onKey);
        return () => window.removeEventListener("keydown", onKey);
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [selected, drawings, sym]);
    const pickTool = (t) => {
        setPending(null);
        setTool(tool === t ? "cursor" : t);
    };
    return (_jsx("div", { className: full ? "chart-full" : undefined, children: _jsxs(Card, { title: embedded ? undefined : `Chart · ${sym}`, children: [_jsxs("div", { className: "row wrap", children: [_jsx("button", { type: "button", className: "small chart-full-btn", "aria-label": full ? "Close full screen" : "Full screen chart", onClick: () => setFull(!full), children: full ? "✕ Close" : "⤢ Full screen" }), !embedded && (_jsx("select", { "aria-label": "Symbol", value: sym, onChange: (e) => navigate(`/charts/${encodeURIComponent(e.target.value)}`), children: [...new Set([sym, ...cfg.symbols])].map((s) => (_jsx("option", { children: s }, s))) })), _jsx("select", { "aria-label": "Resolution", value: res, onChange: (e) => setRes(e.target.value), children: cfg.resolutions.map((r) => (_jsx("option", { children: r }, r))) }), _jsx(Dropdown, { label: `Indicators (${[showInd, studies.rsi, ...EMAS.map((e) => studies.ema[e.len] ?? true)].filter(Boolean).length})`, className: "ind-menu", testId: "indicators-menu", children: _jsxs("div", { className: "menu-col", children: [cfg.mark_candles && (_jsxs("label", { className: "check", children: [_jsx("input", { type: "checkbox", checked: mark, onChange: (e) => setMark(e.target.checked) }), " ", "Mark price"] })), _jsxs("label", { className: "inline", children: ["My trades", _jsxs("select", { "aria-label": "My trades", value: own, onChange: (e) => setOwn(e.target.value), children: [_jsx("option", { value: "trades", children: "trades" }), _jsx("option", { value: "fills", children: "every fill" }), _jsx("option", { value: "off", children: "hide" })] })] }), _jsxs("label", { className: "check", children: [_jsx("input", { type: "checkbox", checked: showInd, onChange: (e) => setShowInd(e.target.checked) }), " ", "Bayesian + OB"] }), EMAS.map((e) => (_jsxs("label", { className: "check", children: [_jsx("input", { type: "checkbox", checked: studies.ema[e.len] ?? true, onChange: (ev) => setStudies({
                                                    ...studies,
                                                    ema: { ...studies.ema, [e.len]: ev.target.checked },
                                                }) }), " ", _jsxs("span", { style: { color: e.color }, children: ["EMA ", e.len] })] }, e.len))), _jsxs("label", { className: "check", children: [_jsx("input", { type: "checkbox", checked: studies.rsi, onChange: (ev) => setStudies({ ...studies, rsi: ev.target.checked }) }), " ", "RSI ", RSI_LEN] })] }) }), _jsx(Dropdown, { label: tool === "cursor" ? "Draw" : `Drawing: ${TOOL_LABEL[tool]}`, className: "draw-menu", testId: "draw-menu", children: (close) => (_jsxs("div", { className: "menu-col", children: [["cursor", "trend", "hline", "box"].map((t) => (_jsxs("button", { type: "button", className: `menu-item ${tool === t ? "on" : ""}`, "aria-pressed": tool === t, "aria-label": TOOL_LABEL[t], onClick: () => {
                                            pickTool(t);
                                            close();
                                        }, children: [_jsx("span", { className: "glyph", "aria-hidden": "true", children: TOOL_GLYPH[t] }), TOOL_LABEL[t]] }, t))), _jsx("span", { className: "draw-colors", role: "radiogroup", "aria-label": "Drawing colour", children: DRAW_COLORS.map((col) => (_jsx("button", { type: "button", role: "radio", "aria-checked": drawColor === col, "aria-label": `colour ${col}`, className: `swatch ${drawColor === col ? "on" : ""}`, style: { background: col }, onClick: () => {
                                                setDrawColor(col);
                                                if (selected)
                                                    setDrawings(drawings.map((d) => d.id === selected ? { ...d, color: col } : d));
                                            } }, col))) }), _jsx("button", { type: "button", className: "menu-item", disabled: !drawings.length, onClick: () => {
                                            if (window.confirm(`Remove all ${drawings.length} drawings on ${sym}?`)) {
                                                setDrawings([]);
                                                setSelected(null);
                                            }
                                            close();
                                        }, children: "Clear all drawings" })] })) }), selected && (_jsx("button", { type: "button", className: "small-btn", onClick: () => {
                                setDrawings(drawings.filter((d) => d.id !== selected));
                                setSelected(null);
                            }, children: "Delete" })), studies.rsi && lastRsi !== null && (_jsxs("span", { className: "small rsi-now", "data-testid": "rsi-now", style: { color: RSI_COLORS[rsiZone(lastRsi)] }, children: [lastRsi.toFixed(1), " \u00B7 ", rsiState(lastRsi)] }))] }), showInd && (_jsx(IndicatorPanel, { value: settings, saved: saved, onChange: (value) => setEdit({ base: saved, value }), onSaved: () => strategies.reload() })), _jsx(ErrorText, { error: candles.error }), candles.data && candles.data.length === 0 && (_jsxs("p", { className: "muted", children: ["No candles stored for ", sym, " yet. Only MD_SYMBOLS are recorded."] })), showInd && have > 0 && have < need && (_jsxs("p", { className: "warn small chart-warmup", "data-testid": "indicator-warmup", children: ["Only ", have, " bars of ", res, " history: the indicator needs about ", need, " ", "before its signals match TradingView. Older signals here may differ. More history: backfill 1m candles (README, \"Market Data agent\")."] })), _jsx("div", { className: `draw-hint-row ${tool === "cursor" && !selected ? "idle" : ""}`, children: _jsx("span", { className: "muted small", "data-testid": "draw-hint", children: tool === "hline"
                            ? "Click a price to place the line."
                            : tool === "trend" || tool === "box"
                                ? pending
                                    ? "Click the second point (Esc cancels)."
                                    : "Click the first point."
                                : selected
                                    ? "Selected: pick a colour, Delete removes it."
                                    : drawings.length
                                        ? `${drawings.length} drawing${drawings.length > 1 ? "s" : ""} · click one to select`
                                        : "Draw trend lines, levels and boxes." }) }), _jsxs("div", { className: `chart-wrap ${tool !== "cursor" ? "drawing" : ""}`, children: [move?.spec.drag && (_jsxs("div", { className: "move-bar", role: "alertdialog", "aria-label": "Move order", children: [_jsxs("span", { children: ["Move ", _jsx("b", { children: move.spec.drag.label }), " from ", move.spec.price, " to", " ", _jsx("b", { children: move.to }), "?"] }), _jsx("button", { type: "button", className: "primary small", disabled: moving, onClick: () => void doMove(move), children: moving ? "Moving…" : "Move" }), _jsx("button", { type: "button", className: "small", disabled: moving, onClick: () => {
                                        putBack(move);
                                        setMove(null);
                                    }, children: "Cancel" })] })), _jsx("div", { className: "chart", ref: box, "data-testid": "chart" }), showInd && t && (_jsxs("div", { className: "indicator-table", "data-testid": "indicator-table", children: [_jsxs("div", { children: ["Probability of up trend:", " ", _jsxs("b", { className: t.posterior > 0.5 ? "pos" : "neg", children: [(t.posterior * 100).toFixed(1), "%"] })] }), _jsxs("table", { children: [_jsx("thead", { children: _jsxs("tr", { children: [_jsx("th", { children: "MA" }), _jsx("th", { children: "Slow" }), _jsx("th", { children: "Fast" })] }) }), _jsx("tbody", { children: t.rows.map(([name, s, f]) => (_jsxs("tr", { children: [_jsx("td", { children: name }), _jsx("td", { children: Number.isFinite(s) ? s.toFixed(2) : "—" }), _jsx("td", { children: Number.isFinite(f) ? f.toFixed(2) : "—" })] }, name))) })] })] }))] }), _jsxs("details", { className: "chart-about", children: [_jsx("summary", { className: "muted small", children: "About this chart" }), _jsx("p", { className: "muted small", children: "Markers: your trades (L/S arrow at entry, dot with the net result at exit, dashed line between: green win, red loss; details in the Journal) or every fill (B/S); indicator LONG/SHORT (filtered), dots (raw threshold crosses), TP (order-block take-profit). Lines: open orders (dashed = limit, dotted = trigger), position entry and liquidation, order-block bands." })] }), _jsx("p", { className: "muted small chart-credit", children: _jsx("a", { href: "https://www.tradingview.com/", target: "_blank", rel: "noopener noreferrer", children: "Charts by TradingView" }) })] }) }));
}
