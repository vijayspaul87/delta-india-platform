// Live feed from WS /stream: kill switch, agent health, mark prices, candle updates, and
// "something changed" signals (orders, positions, fills, outcomes, alerts). Pages re-read the
// REST views when a signal arrives, so the REST endpoints stay the source of truth.
import { useSyncExternalStore } from "react";
import { type AgentHealth, type KillState, renewLogin } from "./api";

export type Topic =
  | "orders"
  | "positions"
  | "fills"
  | "intents"
  | "alerts"
  | "kill";

export interface LiveEvent {
  type: "event";
  stream: string;
  kind: string;
  data: Record<string, unknown>;
}

export interface LiveState {
  connected: boolean;
  /** when `connected` last changed, and when any price last arrived (this device's clock, ms) */
  since: number;
  priceAt: number | null;
  kill: KillState | null;
  health: AgentHealth;
  marks: Record<string, { price: number; ts: number }>;
  versions: Record<Topic, number>;
}

const TOPICS: Record<string, Topic[]> = {
  "acct.orders": ["orders"],
  "acct.positions": ["positions"],
  "acct.fills": ["fills", "positions"],
  "trade.outcomes": ["intents", "orders", "positions"],
  alerts: ["alerts"],
};

export function initialState(): LiveState {
  return {
    connected: false,
    since: Date.now(),
    priceAt: null,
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
export function reduce(s: LiveState, msg: Record<string, unknown>): LiveState {
  const bump = (v: LiveState["versions"], topics: Topic[]) => {
    const out = { ...v };
    for (const t of topics) out[t] += 1;
    return out;
  };
  switch (msg.type) {
    case "snapshot":
      return {
        ...s,
        kill: (msg.kill_switch as KillState) ?? s.kill,
        versions: bump(s.versions, ["orders", "positions", "kill"]),
      };
    case "health":
      return { ...s, health: (msg.agents as AgentHealth) ?? {} };
    case "event": {
      const e = msg as unknown as LiveEvent;
      if (e.stream === "md.mark_price") {
        const sym = String(e.data.symbol);
        const price = Number(e.data.price);
        if (!Number.isFinite(price)) return s;
        const ts = Number(e.data.ts_us ?? 0) / 1e6 || Date.now() / 1000;
        return { ...s, priceAt: Date.now(), marks: { ...s.marks, [sym]: { price, ts } } };
      }
      const topics = [...(TOPICS[e.stream] ?? [])];
      let kill = s.kill;
      // Jarvis's kill switch comes as its own alert (it only sets the flag)
      const jarvisKill =
        e.kind === "jarvis.act" &&
        String(e.data.agent ?? "").startsWith("jarvis:kill");
      if (e.stream === "alerts" && (e.kind.startsWith("kill") || jarvisKill)) {
        topics.push("kill");
        if (e.kind === "kill.released") kill = { active: false, reason: null };
        else if (
          e.kind === "kill.manual" ||
          e.kind === "kill.auto" ||
          jarvisKill
        )
          kill = {
            active: true,
            reason: String(e.data.reason ?? e.data.title ?? e.kind),
          };
        // kill.executed is the report of a kill already shown: it must not switch the header
        // back on after a quick release
      }
      return topics.length || kill !== s.kill
        ? { ...s, kill, versions: bump(s.versions, topics) }
        : s;
    }
    default:
      return s;
  }
}

type CandleListener = (data: Record<string, unknown>) => void;
type EventListener = (e: LiveEvent) => void;

/** Prices come every few seconds and the server answers a ping every 25 s. */
const SILENT_MS = 35_000;

class Live {
  state: LiveState = initialState();
  private ws: WebSocket | null = null;
  private listeners = new Set<() => void>();
  private candleListeners = new Set<CandleListener>();
  private eventListeners = new Set<EventListener>();
  /** the charts on screen: "symbol|resolution" -> how many listeners */
  private candleSubs = new Map<string, number>();
  private retry = 0;
  private timer: ReturnType<typeof setTimeout> | null = null;
  private wanted = false;
  private heardAt = 0;
  onUnauthorized: (() => void) | null = null;

  subscribe = (cb: () => void) => {
    this.listeners.add(cb);
    return () => this.listeners.delete(cb);
  };
  getState = () => this.state;

  private set(s: LiveState) {
    if (s === this.state) return;
    this.state = s;
    this.listeners.forEach((l) => l());
  }

  setKill(kill: KillState) {
    this.set({
      ...this.state,
      kill,
      versions: { ...this.state.versions, kill: this.state.versions.kill + 1 },
    });
  }

  start() {
    this.wanted = true;
    if (this.timer) clearTimeout(this.timer);
    if (!this.ws) this.connect();
  }

  stop() {
    this.wanted = false;
    if (this.timer) clearTimeout(this.timer);
    this.ws?.close();
    this.ws = null;
  }

  /** The page is looked at again. A phone that slept often keeps a dead connection that never says
   * it closed, or waits up to 30 s for the next try: connect at once. */
  wake() {
    if (!this.wanted) return;
    const old = this.ws;
    if (old && (old.readyState === 0 || Date.now() - this.heardAt < SILENT_MS)) return;
    if (this.timer) clearTimeout(this.timer);
    this.connect();
    old?.close();
    if (this.state.connected) this.set({ ...this.state, connected: false, since: Date.now(), marks: {} });
  }

  private connect() {
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const ws = new WebSocket(`${proto}//${window.location.host}/stream`);
    this.ws = ws;
    let pinger: ReturnType<typeof setInterval> | null = null;
    ws.onopen = () => {
      this.retry = 0;
      this.heardAt = Date.now();
      this.set({ ...this.state, connected: true, since: Date.now() });
      this.sendCandleSubs();
      pinger = setInterval(
        () => ws.readyState === WebSocket.OPEN && ws.send("ping"),
        25_000,
      );
    };
    ws.onmessage = (m) => {
      this.heardAt = Date.now();
      let msg: Record<string, unknown>;
      try {
        msg = JSON.parse(String(m.data));
      } catch {
        return;
      }
      if (msg.type === "event") {
        const e = msg as unknown as LiveEvent;
        if (e.stream === "md.candles") {
          this.candleListeners.forEach((l) => l(e.data));
          return;
        }
        this.eventListeners.forEach((l) => l(e));
      } else if (msg.type === "snapshot") {
        // open positions on (re)connect: listeners that need a starting point (sounds)
        const e: LiveEvent = {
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
      if (pinger) clearInterval(pinger);
      // stop() then start() before this close arrived: a newer socket is live, leave it alone
      if (this.ws !== null && this.ws !== ws) return;
      this.ws = null;
      // the marks go with the connection: a price from before the drop must not be used for
      // an order's stop and target (the screens fall back to the fresh quote)
      this.set({
        ...this.state,
        // a failed retry is still the same outage
        since: this.state.connected ? Date.now() : this.state.since,
        connected: false,
        marks: {},
      });
      if (!this.wanted) return;
      if (ev.code === 4401) {
        // often only this connection's login is old (another tab renewed it): the login page
        // is for when the server says it is really over
        void renewLogin().then((login) => {
          if (!this.wanted || this.ws) return;
          if (login === "lost") this.onUnauthorized?.();
          else this.again();
        });
        return;
      }
      this.again();
    };
  }

  private again() {
    if (this.timer) clearTimeout(this.timer);
    const delay =
      Math.min(30_000, 1000 * 2 ** this.retry) * (0.5 + Math.random() / 2);
    this.retry += 1;
    this.timer = setTimeout(() => this.connect(), delay);
  }

  private sendCandleSubs() {
    if (this.ws?.readyState !== WebSocket.OPEN) return;
    const subs = [...this.candleSubs.keys()].map((k) => {
      const [symbol, resolution] = k.split("|");
      return { symbol, resolution };
    });
    this.ws.send(JSON.stringify({ type: "candles", subs }));
  }

  /** Receive candle updates for a chart. Several charts can watch at once (multi-chart): each
   * listener only gets the candles of its own symbol and resolution. */
  watchCandles(
    symbol: string,
    resolution: string,
    cb: CandleListener,
  ): () => void {
    const key = `${symbol}|${resolution}`;
    const own: CandleListener = (d) => {
      if (d.symbol === symbol && d.resolution === resolution) cb(d);
    };
    this.candleSubs.set(key, (this.candleSubs.get(key) ?? 0) + 1);
    this.candleListeners.add(own);
    this.sendCandleSubs();
    return () => {
      this.candleListeners.delete(own);
      const n = (this.candleSubs.get(key) ?? 1) - 1;
      if (n > 0) this.candleSubs.set(key, n);
      else this.candleSubs.delete(key);
      this.sendCandleSubs();
    };
  }

  onEvent(cb: EventListener): () => void {
    this.eventListeners.add(cb);
    return () => this.eventListeners.delete(cb);
  }
}

export const live = new Live();
if (typeof document !== "undefined")
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) live.wake();
  });

export function useLive<T>(select: (s: LiveState) => T): T {
  return useSyncExternalStore(live.subscribe, () => select(live.getState()));
}
