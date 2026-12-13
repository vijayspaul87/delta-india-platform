// Live feed from WS /stream: kill switch, agent health, mark prices, candle updates, and
// "something changed" signals (orders, positions, fills, outcomes, alerts). Pages re-read the
// REST views when a signal arrives, so the REST endpoints stay the source of truth.
import { useSyncExternalStore } from "react";
import type { AgentHealth, KillState } from "./api";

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
        return { ...s, marks: { ...s.marks, [sym]: { price, ts } } };
      }
      const topics = [...(TOPICS[e.stream] ?? [])];
      let kill = s.kill;
      if (e.stream === "alerts" && e.kind.startsWith("kill")) {
        topics.push("kill");
        if (e.kind === "kill.released") kill = { active: false, reason: null };
        else kill = { active: true, reason: String(e.data.reason ?? e.kind) };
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

class Live {
  state: LiveState = initialState();
  private ws: WebSocket | null = null;
  private listeners = new Set<() => void>();
  private candleListeners = new Set<CandleListener>();
  private eventListeners = new Set<EventListener>();
  private candleSub: { symbol: string; resolution: string } | null = null;
  private retry = 0;
  private timer: ReturnType<typeof setTimeout> | null = null;
  private pinger: ReturnType<typeof setInterval> | null = null;
  private wanted = false;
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
    if (!this.ws) this.connect();
  }

  stop() {
    this.wanted = false;
    if (this.timer) clearTimeout(this.timer);
    this.ws?.close();
    this.ws = null;
  }

  private connect() {
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const ws = new WebSocket(`${proto}//${window.location.host}/stream`);
    this.ws = ws;
    ws.onopen = () => {
      this.retry = 0;
      this.set({ ...this.state, connected: true });
      if (this.candleSub)
        ws.send(JSON.stringify({ type: "candles", ...this.candleSub }));
      this.pinger = setInterval(
        () => ws.readyState === WebSocket.OPEN && ws.send("ping"),
        25_000,
      );
    };
    ws.onmessage = (m) => {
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
      if (this.pinger) clearInterval(this.pinger);
      if (this.ws === ws) this.ws = null;
      this.set({ ...this.state, connected: false });
      if (ev.code === 4401) {
        this.onUnauthorized?.();
        return;
      }
      if (!this.wanted) return;
      const delay =
        Math.min(30_000, 1000 * 2 ** this.retry) * (0.5 + Math.random() / 2);
      this.retry += 1;
      this.timer = setTimeout(() => this.connect(), delay);
    };
  }

  /** Receive candle updates for one chart (one subscription per connection). */
  watchCandles(
    symbol: string,
    resolution: string,
    cb: CandleListener,
  ): () => void {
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

  onEvent(cb: EventListener): () => void {
    this.eventListeners.add(cb);
    return () => this.eventListeners.delete(cb);
  }
}

export const live = new Live();

export function useLive<T>(select: (s: LiveState) => T): T {
  return useSyncExternalStore(live.subscribe, () => select(live.getState()));
}
