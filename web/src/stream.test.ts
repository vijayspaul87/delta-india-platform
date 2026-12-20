import { describe, expect, it } from "vitest";
import { initialState, reduce } from "./stream";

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
