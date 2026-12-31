import { afterEach, describe, expect, it, vi } from "vitest";
import { initialState, live, reduce } from "./stream";

describe("live reducer", () => {
  it("snapshot sets the kill state and refreshes orders/positions", () => {
    const s = reduce(initialState(), { type: "snapshot", kill_switch: { active: false, reason: null } });
    expect(s.kill).toEqual({ active: false, reason: null });
    expect(s.versions.orders).toBe(1);
    expect(s.versions.positions).toBe(1);
  });
  it("tracks marks and health", () => {
    let s = reduce(initialState(), { type: "health", agents: { risk: { ts: 1 } } });
    expect(s.health.risk).toEqual({ ts: 1 });
    s = reduce(s, { type: "event", stream: "md.mark_price", kind: "mark_price", data: { symbol: "BTCUSD", price: "50000.5", ts_us: 2e6 } });
    expect(s.marks.BTCUSD).toEqual({ price: 50000.5, ts: 2 });
    const same = reduce(s, { type: "event", stream: "md.mark_price", kind: "mark_price", data: { symbol: "X", price: "nan" } });
    expect(same).toBe(s);
  });
  it("account events bump the right topics", () => {
    let s = reduce(initialState(), { type: "event", stream: "acct.fills", kind: "fill", data: {} });
    expect(s.versions).toMatchObject({ fills: 1, positions: 1, orders: 0 });
    s = reduce(s, { type: "event", stream: "trade.outcomes", kind: "intent", data: {} });
    expect(s.versions).toMatchObject({ intents: 1, orders: 1, positions: 2 });
    expect(reduce(s, { type: "event", stream: "md.other", kind: "x", data: {} })).toBe(s);
  });
  it("kill alerts flip the kill state", () => {
    let s = reduce(initialState(), { type: "event", stream: "alerts", kind: "kill.manual", data: { reason: "panic" } });
    expect(s.kill).toEqual({ active: true, reason: "panic" });
    expect(s.versions.alerts).toBe(1);
    s = reduce(s, { type: "event", stream: "alerts", kind: "kill.released", data: {} });
    expect(s.kill?.active).toBe(false);
  });
  it("a kill report does not switch the header back on; Jarvis's kill does", () => {
    let s = reduce(initialState(), { type: "event", stream: "alerts", kind: "kill.released", data: {} });
    s = reduce(s, { type: "event", stream: "alerts", kind: "kill.executed", data: {} });
    expect(s.kill?.active).toBe(false);
    s = reduce(s, {
      type: "event",
      stream: "alerts",
      kind: "jarvis.act",
      data: { agent: "jarvis:kill:7", title: "JARVIS turned the KILL SWITCH ON: orders failing" },
    });
    expect(s.kill).toEqual({ active: true, reason: "JARVIS turned the KILL SWITCH ON: orders failing" });
    // another Jarvis action is not a kill
    const t = reduce(initialState(), { type: "event", stream: "alerts", kind: "jarvis.act", data: { agent: "jarvis:pause:1" } });
    expect(t.kill).toBe(initialState().kill);
  });
});

describe("live connection told to log in (4401)", () => {
  class FakeWs {
    static all: FakeWs[] = [];
    readyState = 0;
    onclose: ((e: { code: number }) => void) | null = null;
    constructor() {
      FakeWs.all.push(this);
    }
    close() {}
    send() {}
  }
  afterEach(() => {
    live.stop();
    live.onUnauthorized = null;
    FakeWs.all = [];
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });
  const drop = async (statuses: number[]) => {
    vi.useFakeTimers();
    vi.stubGlobal("window", { location: { protocol: "https:", host: "x" } });
    vi.stubGlobal("WebSocket", FakeWs);
    vi.stubGlobal("fetch", vi.fn(async () => new Response(null, { status: statuses.shift() ?? 500 })));
    const lost = vi.fn();
    live.onUnauthorized = lost;
    live.start();
    FakeWs.all[0]!.onclose!({ code: 4401 });
    await vi.advanceTimersByTimeAsync(3000);
    return { lost, sockets: FakeWs.all.length };
  };
  it("connects again when another tab renewed the login", async () => {
    const r = await drop([200]);
    expect(r.lost).not.toHaveBeenCalled();
    expect(r.sockets).toBe(2);
  });
  it("keeps trying while the server does not answer", async () => {
    const r = await drop([502]);
    expect(r.lost).not.toHaveBeenCalled();
    expect(r.sockets).toBe(2);
  });
  it("shows the login when it is really over", async () => {
    const r = await drop([401, 401]);
    expect(r.lost).toHaveBeenCalledTimes(1);
    expect(r.sockets).toBe(1);
  });
  it("a phone that slept: a silent connection is replaced at once, a good one is kept", async () => {
    vi.useFakeTimers();
    vi.stubGlobal("window", { location: { protocol: "https:", host: "x" } });
    vi.stubGlobal("WebSocket", FakeWs);
    live.start();
    const first = FakeWs.all[0]! as unknown as WebSocket & { readyState: number };
    live.wake();
    expect(FakeWs.all.length).toBe(1); // still connecting
    first.readyState = 1;
    first.onopen!({} as Event);
    live.wake();
    expect(FakeWs.all.length).toBe(1);
    await vi.advanceTimersByTimeAsync(60_000);
    live.wake();
    expect(FakeWs.all.length).toBe(2);
    expect(live.getState().connected).toBe(false);
    first.onclose!({ code: 1006 } as CloseEvent); // the old one's late goodbye changes nothing
    await vi.advanceTimersByTimeAsync(60_000);
    expect(FakeWs.all.length).toBe(2);
  });
});
