import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { ColorType, LineSeries, createChart, } from "lightweight-charts";
import { chartColors, getTheme } from "../theme";
import { useEffect, useRef, useState } from "react";
import { ApiError, get, post } from "../api";
import { fmt, time } from "../format";
import { useAction, useQuery } from "../hooks";
import { Badge, Empty, ErrorText, toast } from "./ui";
const DAYS = [30, 60, 90, 180, 365];
const START_EQUITY = 10_000; // the simulator's starting equity (USD)
const date = (t) => t ? new Date(t * 1000).toISOString().slice(0, 10) : "—";
const rCls = (v) => (v > 0 ? "pos" : v < 0 ? "neg" : "");
function EquityChart({ points, start, }) {
    const box = useRef(null);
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
        const seen = new Map();
        for (const [t, e] of points)
            seen.set(t, e);
        s.setData([...seen]
            .sort((a, b) => a[0] - b[0])
            .map(([t, e]) => ({ time: t, value: e })));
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
    return _jsx("div", { className: "equity-chart", ref: box, "data-testid": "equity-chart" });
}
function StatsRow({ name, s }) {
    if (!s)
        return null;
    return (_jsxs("tr", { children: [_jsx("td", { children: name }), _jsx("td", { children: s.trades }), _jsxs("td", { children: [s.win_rate, "%"] }), _jsxs("td", { className: rCls(s.avg_r), children: [s.avg_r >= 0 ? "+" : "", s.avg_r.toFixed(2), "R"] }), _jsx("td", { children: s.profit_factor ?? "—" }), _jsxs("td", { className: rCls(s.return_pct), children: [s.return_pct >= 0 ? "+" : "", s.return_pct, "%"] }), _jsxs("td", { children: [s.max_dd_pct, "%"] })] }));
}
const STATS_HEAD = (_jsxs("tr", { children: [_jsx("th", {}), _jsx("th", { children: "Trades" }), _jsx("th", { children: "Win" }), _jsx("th", { children: "Avg per trade" }), _jsx("th", { children: "Profit factor" }), _jsx("th", { children: "Return" }), _jsx("th", { children: "Max DD" })] }));
function Result({ bt }) {
    const r = bt.result;
    if (!r)
        return null;
    const c = r.config;
    const setups = Object.entries(r.by_setup);
    return (_jsxs("div", { "data-testid": "backtest-result", children: [_jsxs("p", { className: "small", children: [_jsx("b", { children: bt.strategy }), " on ", c.symbol, " (", c.price, " price), ", date(c.from), " \u2192", " ", date(c.to), ", ", c.bars, " bars of ", String(c.params.ltf_minutes), "m, risk", " ", c.risk_pct, "% per trade, after fees (incl. GST) and slippage."] }), c.short_history && (_jsxs("p", { className: "warn small", children: ["Short history: the indicators need about", " ", Math.round(c.warmup_minutes / 1440), " days to warm up, so early signals here are less reliable. Backfill more 1m candles for a fuller test."] })), _jsx("div", { className: "scroll", children: _jsxs("table", { children: [_jsx("thead", { children: STATS_HEAD }), _jsxs("tbody", { children: [_jsx(StatsRow, { name: "Whole period", s: r.all }), _jsx(StatsRow, { name: "First two thirds", s: r.in_sample }), _jsx(StatsRow, { name: "Last third", s: r.out_of_sample }), setups.map(([k, s]) => (_jsx(StatsRow, { name: k.replace(":", " · "), s: s }, k)))] })] }) }), _jsxs("p", { className: "muted small", children: ["Exits:", " ", Object.entries(r.exits)
                        .map(([k, v]) => `${k} ${v}`)
                        .join(", ") || "none", ". \"Last third\" is the honest check: a strategy that only works in the first part is probably fitted to noise."] }), r.equity.length > 0 ? (_jsx(EquityChart, { points: r.equity, start: START_EQUITY })) : (_jsx(Empty, { children: "No trades in this period." })), _jsx("h4", { children: "By month" }), _jsx("div", { className: "scroll", children: _jsxs("table", { children: [_jsx("thead", { children: STATS_HEAD }), _jsx("tbody", { children: Object.entries(r.by_month).map(([m, s]) => (_jsx(StatsRow, { name: m, s: s }, m))) })] }) }), _jsx("h4", { children: "Trades (newest first, last 100)" }), _jsx("div", { className: "scroll", children: _jsxs("table", { children: [_jsx("thead", { children: _jsxs("tr", { children: [_jsx("th", { children: "Entry" }), _jsx("th", { children: "Side" }), _jsx("th", { children: "Setup" }), _jsx("th", { children: "Entry price" }), _jsx("th", { children: "Exit price" }), _jsx("th", { children: "Exit" }), _jsx("th", { children: "R" }), _jsx("th", { children: "P&L" })] }) }), _jsx("tbody", { children: r.trades
                                .slice(-100)
                                .reverse()
                                .map((t, i) => (_jsxs("tr", { children: [_jsx("td", { className: "small", children: time(new Date(t.entry_time * 1000).toISOString()) }), _jsx("td", { children: t.side === 1 ? (_jsx(Badge, { kind: "ok", children: "long" })) : (_jsx(Badge, { kind: "critical", children: "short" })) }), _jsx("td", { children: t.setup }), _jsx("td", { children: fmt(t.entry, 2) }), _jsx("td", { children: fmt(t.exit, 2) }), _jsx("td", { className: "small", children: t.reason }), _jsx("td", { className: rCls(t.r), children: t.r.toFixed(2) }), _jsx("td", { className: rCls(t.pnl), children: fmt(t.pnl, 2) })] }, i))) })] }) })] }));
}
/** Run a backtest of a strategy's saved settings on the candles stored on the server. */
export function BacktestPanel({ strategies }) {
    const testable = strategies.filter((s) => s.schema);
    const [strategy, setStrategy] = useState(testable[0]?.name ?? "");
    const current = testable.find((s) => s.name === strategy) ?? testable[0];
    const schema = current?.schema;
    const savedSymbol = String(current?.params?.symbol ??
        schema?.defaults.symbol ??
        "");
    const symbols = (schema?.fields.find((f) => f.key === "symbol")?.options ?? []).map(String);
    const [symbol, setSymbol] = useState(null);
    const [days, setDays] = useState(90);
    const [price, setPrice] = useState("mark");
    const [risk, setRisk] = useState("1");
    const [viewing, setViewing] = useState(null);
    const [shown, setShown] = useState(null);
    const history = useQuery("/backtests");
    const a = useAction();
    // poll the selected run until it is finished
    useEffect(() => {
        if (!viewing)
            return;
        let stop = false;
        const tick = async () => {
            try {
                const bt = await get(`/backtests/${viewing}`);
                if (stop)
                    return;
                setShown(bt);
                if (bt.status === "running")
                    setTimeout(() => void tick(), 1500);
                else
                    history.reload();
            }
            catch {
                /* shown as an empty result */
            }
        };
        void tick();
        return () => {
            stop = true;
        };
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [viewing]);
    const run = () => a.run(async () => {
        try {
            const r = await post("/backtests", {
                strategy: current?.name,
                symbol: symbol ?? savedSymbol,
                days,
                price,
                risk_pct: Number(risk),
            });
            setShown(null);
            setViewing(r.id);
            history.reload();
        }
        catch (e) {
            if (e instanceof ApiError && e.status === 409)
                toast("error", "A backtest is already running: wait for it to finish");
            else
                throw e;
        }
    });
    if (!testable.length)
        return _jsx(Empty, { children: "No strategy can be backtested yet." });
    const sel = shown && shown.id === viewing ? shown : null;
    return (_jsxs("div", { className: "backtest-panel", children: [_jsxs("div", { className: "row wrap", children: [_jsxs("label", { children: ["Strategy", _jsx("select", { "aria-label": "Backtest strategy", value: current?.name, onChange: (e) => (setStrategy(e.target.value), setSymbol(null)), children: testable.map((s) => (_jsx("option", { children: s.name }, s.name))) })] }), _jsxs("label", { children: ["Symbol", _jsx("select", { "aria-label": "Backtest symbol", value: symbol ?? savedSymbol, onChange: (e) => setSymbol(e.target.value), children: symbols.map((s) => (_jsx("option", { children: s }, s))) })] }), _jsxs("label", { children: ["Period", _jsx("select", { "aria-label": "Backtest period", value: days, onChange: (e) => setDays(Number(e.target.value)), children: DAYS.map((d) => (_jsxs("option", { value: d, children: ["last ", d, " days"] }, d))) })] }), _jsxs("label", { children: ["Prices", _jsxs("select", { "aria-label": "Backtest prices", value: price, onChange: (e) => setPrice(e.target.value), children: [_jsx("option", { value: "mark", children: "mark price (recommended)" }), _jsx("option", { value: "traded", children: "traded price" })] })] }), _jsxs("label", { children: ["Risk per trade %", _jsx("input", { "aria-label": "Backtest risk", type: "number", min: 0.05, max: 5, step: 0.05, value: risk, onChange: (e) => setRisk(e.target.value) })] }), _jsx("button", { className: "primary", onClick: () => void run(), disabled: a.busy || sel?.status === "running", children: sel?.status === "running" ? "Running…" : "Run backtest" })] }), _jsxs("p", { className: "muted small", children: ["Uses ", current?.name, "'s saved settings (its Settings box above) on the 1m candles stored on this server, with Delta's fees plus GST and slippage. Places no orders. Testnet traded prices have unrealistic spikes; mark price is the honest test."] }), _jsx(ErrorText, { error: a.error ?? history.error }), sel?.status === "running" && (_jsx("p", { "data-testid": "backtest-running", children: "Running\u2026 this takes a few seconds to a minute." })), sel?.status === "failed" && (_jsxs("p", { className: "error", children: ["Backtest failed: ", sel.error] })), sel?.status === "done" && _jsx(Result, { bt: sel }), _jsx("h4", { children: "Previous runs" }), history.data?.length ? (_jsx("div", { className: "scroll", children: _jsxs("table", { children: [_jsx("thead", { children: _jsxs("tr", { children: [_jsx("th", { children: "Started" }), _jsx("th", { children: "Strategy" }), _jsx("th", { children: "Symbol" }), _jsx("th", { children: "Period" }), _jsx("th", { children: "Trades" }), _jsx("th", { children: "Avg per trade" }), _jsx("th", { children: "Return" }), _jsx("th", { children: "Status" }), _jsx("th", {})] }) }), _jsx("tbody", { children: history.data.map((b) => (_jsxs("tr", { children: [_jsx("td", { className: "small", children: time(b.created_at) }), _jsx("td", { children: b.strategy }), _jsx("td", { children: b.request.symbol ?? "saved" }), _jsxs("td", { children: [b.request.days, "d ", b.request.price] }), _jsx("td", { children: b.summary?.all?.trades ?? "" }), _jsx("td", { className: rCls(b.summary?.all?.avg_r ?? 0), children: b.summary ? `${b.summary.all.avg_r.toFixed(2)}R` : "" }), _jsx("td", { children: b.summary ? `${b.summary.all.return_pct}%` : "" }), _jsx("td", { children: b.status === "done" ? (_jsx(Badge, { kind: "ok", children: "done" })) : b.status === "failed" ? (_jsx(Badge, { kind: "critical", children: "failed" })) : (_jsx(Badge, { kind: "info", children: "running" })) }), _jsx("td", { children: _jsx("button", { className: "small", onClick: () => setViewing(b.id), disabled: viewing === b.id, children: "View" }) })] }, b.id))) })] }) })) : (_jsx(Empty, { children: "No backtests yet." }))] }));
}
