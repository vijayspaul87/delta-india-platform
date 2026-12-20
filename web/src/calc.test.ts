import { describe, expect, it } from "vitest";
import { buildOrder, emptyTicket, liqDistancePct, needsSecondConfirm, notional, positionEffect, unrealizedPnl } from "./calc";

const vanilla = { contract_value: "0.001", notional_type: "vanilla" };
const inverse = { contract_value: "1", notional_type: "inverse" };

describe("pnl maths", () => {
  it("vanilla and inverse unrealized PnL", () => {
    expect(unrealizedPnl("10", "50000", "51000", vanilla)).toBeCloseTo(10);
    expect(unrealizedPnl("-10", "50000", "51000", vanilla)).toBeCloseTo(-10);
    expect(unrealizedPnl("100", "50000", "51000", inverse)).toBeCloseTo(100 * (1 / 50000 - 1 / 51000));
    expect(unrealizedPnl(null, "1", "1", vanilla)).toBeNull();
  });
  it("distance to liquidation and notional", () => {
    expect(liqDistancePct("50000", "45000")).toBeCloseTo(10);
    expect(liqDistancePct("50000", null)).toBeNull();
    expect(notional(2, 49000, vanilla)).toBeCloseTo(98);
    expect(notional(-100, 49000, inverse)).toBe(100);
  });
  it("second confirmation above the threshold only", () => {
    expect(needsSecondConfirm(2500, 2000)).toBe(true);
    expect(needsSecondConfirm(2000, 2000)).toBe(false);
    expect(needsSecondConfirm(null, 2000)).toBe(false);
  });
});

describe("buildOrder", () => {
  const t = { ...emptyTicket("BTCUSD"), limitPrice: "49000" };

  it("builds a limit order in the API's shape", () => {
    expect(buildOrder(t)).toEqual({
      body: { symbol: "BTCUSD", side: "buy", size: 1, kind: "limit", limit_price: "49000", time_in_force: "gtc" },
      errors: [],
      warnings: [],
    });
  });
  it("market orders carry no price; stop orders need a trigger", () => {
    expect(buildOrder({ ...t, kind: "market" }).body).toEqual({ symbol: "BTCUSD", side: "buy", size: 1, kind: "market" });
    const s = buildOrder({ ...t, kind: "stop_market" });
    expect(s.body).toBeNull();
    expect(s.errors).toContain("trigger (stop) price required");
    const ok = buildOrder({ ...t, kind: "stop_limit", stopPrice: "48000", triggerMethod: "mark_price" });
    expect(ok.body).toMatchObject({ stop_price: "48000", limit_price: "49000", stop_trigger_method: "mark_price" });
  });
  it("validates size, prices and flags", () => {
    expect(buildOrder({ ...t, size: "1.5" }).errors[0]).toMatch(/whole number/);
    expect(buildOrder({ ...t, size: "0" }).body).toBeNull();
    expect(buildOrder({ ...t, limitPrice: "-1" }).errors).toContain("limit price required");
    expect(buildOrder({ ...t, limitPrice: "1e5" }).body).toBeNull();
    expect(buildOrder({ ...t, postOnly: true, tif: "ioc" }).errors).toContain("post-only cannot be IOC");
    expect(buildOrder({ ...t, postOnly: true, reduceOnly: true }).body).toMatchObject({ post_only: true, reduce_only: true });
    expect(buildOrder({ ...t, symbol: "" }).errors).toContain("choose a symbol");
  });
  it("brackets: needs a leg and warns on the wrong side", () => {
    expect(buildOrder({ ...t, bracket: true }).errors).toContain("bracket needs a stop-loss and/or take-profit");
    const b = buildOrder({ ...t, bracket: true, stopLoss: "50000", takeProfit: "48000" });
    expect(b.body).toMatchObject({ bracket_stop_loss_price: "50000", bracket_take_profit_price: "48000" });
    expect(b.warnings).toHaveLength(2);
    const ok = buildOrder({ ...t, side: "sell", bracket: true, stopLoss: "50000", takeProfit: "48000" });
    expect(ok.warnings).toEqual([]);
  });
  it("warns when the limit is far from the mark", () => {
    expect(buildOrder(t, 52000).warnings[0]).toMatch(/5\.8% from the mark/);
    expect(buildOrder(t, 49100).warnings).toEqual([]);
  });
});


describe("positionEffect", () => {
  it("describes adding, reducing, closing and flipping", () => {
    expect(positionEffect(0, "buy", 1)).toMatchObject({ after: 1, adds: false, text: "Opens long 1." });
    expect(positionEffect(3, "buy", 1)).toMatchObject({ after: 4, adds: true, text: "You already hold long 3; this makes it long 4." });
    expect(positionEffect(3, "sell", 1)).toMatchObject({ after: 2, adds: false, text: "Reduces your long 3 to long 2." });
    expect(positionEffect(3, "sell", 3).text).toBe("Closes your long 3.");
    expect(positionEffect(1, "sell", 2)).toMatchObject({ after: -1, flips: true, text: "Closes your long 1 and opens short 1." });
    expect(positionEffect(1, "sell", 2, true)).toMatchObject({ after: 0, flips: false });
    expect(positionEffect(-2, "sell", 1).adds).toBe(true);
  });
});

describe("canBreakeven", () => {
  it("only once price is past the entry on the winning side", async () => {
    const { canBreakeven } = await import("./calc");
    expect(canBreakeven("10", "45000", "45200")).toBe(true); // long in profit
    expect(canBreakeven("10", "45000", "44900")).toBe(false); // long under water
    expect(canBreakeven("-10", "45000", "44900")).toBe(true); // short in profit
    expect(canBreakeven("-10", "45000", "45100")).toBe(false);
    expect(canBreakeven("0", "45000", "45100")).toBe(false);
  });
});

describe("trail stop and part profit", () => {
  const t = { ...emptyTicket("BTCUSD"), limitPrice: "50000", bracket: true, stopLoss: "49500", trail: true, partial: false };
  it("go with an order that has a stop-loss, ticked or unticked", () => {
    expect(buildOrder(t).body).toMatchObject({ trail: true, partial: false });
  });
  it("are left out when untouched (the Risk page decides), without a stop-loss, or on a reduce-only order", () => {
    const b = buildOrder({ ...t, trail: undefined, partial: undefined }).body;
    expect(b && "trail" in b).toBe(false);
    expect(buildOrder({ ...t, stopLoss: "", takeProfit: "51000" }).body?.trail).toBeUndefined();
    expect(buildOrder({ ...t, reduceOnly: true }).body?.trail).toBeUndefined();
  });
});

describe("wholeLots", () => {
  it("takes digits only", async () => {
    const { wholeLots } = await import("./calc");
    expect([wholeLots("12"), wholeLots(" 3 "), wholeLots(5)]).toEqual([12, 3, 5]);
    expect([wholeLots("1e3"), wholeLots("0x10"), wholeLots("1.5"), wholeLots(""), wholeLots("-2")]).toEqual([0, 0, 0, 0, 0]);
  });
});
