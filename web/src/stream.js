// Live feed from WS /stream: kill switch, agent health, mark prices, candle updates, and
// "something changed" signals (orders, positions, fills, outcomes, alerts). Pages re-read the
// REST views when a signal arrives, so the REST endpoints stay the source of truth.
import { useSyncExternalStore } from "react";
const TOPICS = {
    "acct.orders": ["orders"],
    "acct.positions": ["positions"],
    "acct.fills": ["fills", "positions"],
    "trade.outcomes": ["intents", "orders", "positions"],
    alerts: ["alerts"],
};
export function initialState() {
    return {
        connected: false,
        kill: null,
        health: {},
        marks: {},
        versions: {
            orders: 0,
            positions: 0,
            fills: 0,
            intents: 0,
            alerts: 0,
            kill: 0,
        },
    };
}
/** Pure reducer: state + server message -> new state (exported for tests). */
export function reduce(s, msg) {
    const bump = (v, topics) => {
        const out = { ...v };
        for (const t of topics)
            out[t] += 1;
        return out;
    };
    switch (msg.type) {
        case "snapshot":
            return {
                ...s,
                kill: msg.kill_switch ?? s.kill,
                versions: bump(s.versions, ["orders", "positions", "kill"]),
            };
        case "health":
            return { ...s, health: msg.agents ?? {} };
        case "event": {
            const e = msg;
            if (e.stream === "md.mark_price") {
                const sym = String(e.data.symbol);
                const price = Number(e.data.price);
                if (!Number.isFinite(price))
                    return s;
                const ts = Number(e.data.ts_us ?? 0) / 1e6 || Date.now() / 1000;
                return { ...s, marks: { ...s.marks, [sym]: { price, ts } } };
            }
            const topics = [...(TOPICS[e.stream] ?? [])];
            let kill = s.kill;
            if (e.stream === "alerts" && e.kind.startsWith("kill")) {
                topics.push("kill");
                if (e.kind === "kill.released")
                    kill = { active: false, reason: null };
                else
                    kill = { active: true, reason: String(e.data.reason ?? e.kind) };
            }
            return topics.length || kill !== s.kill
                ? { ...s, kill, versions: bump(s.versions, topics) }
                : s;
        }
        default:
            return s;
    }
}
class Live {
    state = initialState();
    ws = null;
    listeners = new Set();
    candleListeners = new Set();
    eventListeners = new Set();
    candleSub = null;
    retry = 0;
    timer = null;
    pinger = null;
    wanted = false;
    onUnauthorized = null;
    subscribe = (cb) => {
        this.listeners.add(cb);
        return () => this.listeners.delete(cb);
    };
    getState = () => this.state;
    set(s) {
        if (s === this.state)
            return;
        this.state = s;
        this.listeners.forEach((l) => l());
    }
    setKill(kill) {
        this.set({
            ...this.state,
            kill,
            versions: { ...this.state.versions, kill: this.state.versions.kill + 1 },
        });
    }
    start() {
        this.wanted = true;
        if (!this.ws)
            this.connect();
    }
    stop() {
        this.wanted = false;
        if (this.timer)
            clearTimeout(this.timer);
        this.ws?.close();
        this.ws = null;
    }
    connect() {
        const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
        const ws = new WebSocket(`${proto}//${window.location.host}/stream`);
        this.ws = ws;
        ws.onopen = () => {
            this.retry = 0;
            this.set({ ...this.state, connected: true });
            if (this.candleSub)
                ws.send(JSON.stringify({ type: "candles", ...this.candleSub }));
            this.pinger = setInterval(() => ws.readyState === WebSocket.OPEN && ws.send("ping"), 25_000);
        };
        ws.onmessage = (m) => {
            let msg;
            try {
                msg = JSON.parse(String(m.data));
            }
            catch {
                return;
            }
            if (msg.type === "event") {
                const e = msg;
                if (e.stream === "md.candles") {
                    this.candleListeners.forEach((l) => l(e.data));
                    return;
                }
                this.eventListeners.forEach((l) => l(e));
            }
            else if (msg.type === "snapshot") {
                // open positions on (re)connect: listeners that need a starting point (sounds)
                const e = {
                    type: "event",
                    stream: "snapshot",
                    kind: "snapshot",
                    data: msg,
                };
                this.eventListeners.forEach((l) => l(e));
            }
            this.set(reduce(this.state, msg));
        };
        ws.onclose = (ev) => {
            if (this.pinger)
                clearInterval(this.pinger);
            if (this.ws === ws)
                this.ws = null;
            this.set({ ...this.state, connected: false });
            if (ev.code === 4401) {
                this.onUnauthorized?.();
                return;
            }
            if (!this.wanted)
                return;
            const delay = Math.min(30_000, 1000 * 2 ** this.retry) * (0.5 + Math.random() / 2);
            this.retry += 1;
            this.timer = setTimeout(() => this.connect(), delay);
        };
    }
    /** Receive candle updates for one chart (one subscription per connection). */
    watchCandles(symbol, resolution, cb) {
        this.candleSub = { symbol, resolution };
        this.candleListeners.add(cb);
        if (this.ws?.readyState === WebSocket.OPEN)
            this.ws.send(JSON.stringify({ type: "candles", symbol, resolution }));
        return () => {
            this.candleListeners.delete(cb);
            if (this.candleListeners.size === 0) {
                this.candleSub = null;
                if (this.ws?.readyState === WebSocket.OPEN)
                    this.ws.send(JSON.stringify({ type: "candles", symbol: null }));
            }
        };
    }
    onEvent(cb) {
        this.eventListeners.add(cb);
        return () => this.eventListeners.delete(cb);
    }
}
export const live = new Live();
export function useLive(select) {
    return useSyncExternalStore(live.subscribe, () => select(live.getState()));
}
