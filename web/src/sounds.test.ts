// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  classify,
  loadPrefs,
  play,
  savePrefs,
  soundsFor,
  strongest,
  type PosMemo,
} from "./sounds";
import type { LiveEvent } from "./stream";

const ev = (
  stream: string,
  data: Record<string, unknown>,
  kind = "x",
): LiveEvent => ({ type: "event", stream, kind, data });

describe("which sound an event makes", () => {
  it("orders: placed, changed, cancelled; a filled order leaves it to the fill", () => {
    const pos = new Map<string, PosMemo>();
    expect(
      classify(ev("acct.orders", { action: "create", state: "open" }), pos),
    ).toBe("placed");
    expect(
      classify(ev("acct.orders", { action: "update", state: "open" }), pos),
    ).toBe("modified");
    expect(
      classify(
        ev("acct.orders", { action: "delete", state: "cancelled" }),
        pos,
      ),
    ).toBe("cancelled");
    expect(
      classify(ev("acct.orders", { action: "delete", state: "closed" }), pos),
    ).toBeNull();
  });

  it("a closing fill is profit or loss from the remembered entry, long and short", () => {
    const pos = new Map<string, PosMemo>();
    classify(
      ev("acct.positions", { symbol: "BTCUSD", size: 10, entry_price: 100 }),
      pos,
    );
    expect(
      classify(
        ev("acct.fills", { symbol: "BTCUSD", price: 110, position_after: 0 }),
        pos,
      ),
    ).toBe("profit");
    expect(
      classify(
        ev("acct.fills", { symbol: "BTCUSD", price: 90, position_after: 0 }),
        pos,
      ),
    ).toBe("loss");
    classify(
      ev("snapshot", {
        positions: [{ symbol: "ETHUSD", size: -5, entry_price: 50 }],
      }),
      pos,
    );
    expect(
      classify(
        ev("acct.fills", { symbol: "ETHUSD", price: 40, position_after: 0 }),
        pos,
      ),
    ).toBe("profit");
    expect(
      classify(
        ev("acct.fills", { symbol: "ETHUSD", price: 41, position_after: -2 }),
        pos,
      ),
    ).toBe("filled");
  });

  it("a position going flat without a fill still sounds closed", () => {
    const pos = new Map<string, PosMemo>();
    expect(
      classify(
        ev("acct.positions", { symbol: "BTCUSD", size: 3, entry_price: 1 }),
        pos,
      ),
    ).toBeNull();
    expect(
      classify(ev("acct.positions", { symbol: "BTCUSD", size: 0 }), pos),
    ).toBe("closed");
  });

  it("rejections and the kill switch", () => {
    const pos = new Map<string, PosMemo>();
    expect(classify(ev("trade.outcomes", { status: "rejected" }), pos)).toBe(
      "rejected",
    );
    expect(
      classify(ev("trade.outcomes", { status: "accepted" }), pos),
    ).toBeNull();
    expect(classify(ev("alerts", {}, "kill.manual"), pos)).toBe("kill");
    expect(classify(ev("alerts", {}, "news.major"), pos)).toBeNull();
  });

  it("a burst (bracket = three orders) makes one sound, the strongest", () => {
    expect(strongest(["placed", "placed", "placed"])).toBe("placed");
    expect(strongest(["placed", "filled", "cancelled"])).toBe("filled");
    expect(strongest(["profit", "kill"])).toBe("kill");
    expect(strongest([])).toBeNull();
  });
});

describe("playing", () => {
  afterEach(() => {
    vi.useRealTimers();
    localStorage.clear();
  });

  it("prefs default on and persist per device", () => {
    expect(loadPrefs()).toEqual({ sound: true, vibrate: true, popups: "important" });
    savePrefs({ sound: false, vibrate: true, popups: "all" });
    expect(loadPrefs()).toEqual({ sound: false, vibrate: true, popups: "all" });
  });

  it("vibrates with the pattern unless turned off", () => {
    const vibrate = vi.fn();
    Object.defineProperty(navigator, "vibrate", {
      value: vibrate,
      configurable: true,
    });
    play("filled", { sound: false, vibrate: true });
    expect(vibrate).toHaveBeenCalledWith([60, 40, 60]);
    vibrate.mockClear();
    play("filled", { sound: false, vibrate: false });
    expect(vibrate).not.toHaveBeenCalled();
  });

  it("events within 300 ms make one sound", () => {
    vi.useFakeTimers();
    const vibrate = vi.fn();
    Object.defineProperty(navigator, "vibrate", {
      value: vibrate,
      configurable: true,
    });
    savePrefs({ sound: false, vibrate: true });
    let emit: (e: LiveEvent) => void = () => {};
    const stop = soundsFor((cb) => {
      emit = cb;
      return () => {};
    });
    for (let i = 0; i < 3; i++)
      emit(ev("acct.orders", { action: "create", state: "open" }));
    vi.advanceTimersByTime(350);
    expect(vibrate).toHaveBeenCalledTimes(1);
    expect(vibrate).toHaveBeenCalledWith([35]);
    stop();
  });
});
