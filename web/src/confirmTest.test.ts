import { describe, expect, it } from "vitest";
import { confirmLine, confirmRecord, okConfirm, type ConfirmBoard } from "./confirmTest";

const w: NonNullable<ConfirmBoard["watch"]> = {
  side: "buy", state: "watch", time: 1, price: 48862.5, stop: 48042.5, seen: 12, candles: 30,
  entry: null, new_stop: null, r: null, note: "",
}; // prettier-ignore
const b = (x: Partial<typeof w> | null): ConfirmBoard => ({
  symbol: "BTCUSD",
  settings: { rsi: 60, candles: 30 },
  watch: x && { ...w, ...x },
  record: { watched: 3, cancelled: 1, closed: 2, r: -1.25, strong_closed: 2, strong_r: 0.4 },
});

describe("the confirmation test", () => {
  it("says what it is doing", () => {
    expect(confirmLine(undefined)).toBeNull();
    expect(confirmLine(b(null))).toBeNull();
    expect(confirmLine(b({}))).toBe("Watching 48,862.5 (BUY, candle 12 of 30)");
    expect(confirmLine(b({ state: "open", entry: 48916, new_stop: 48507.3 }))).toBe("BUY confirmed 48,916 · stop 48,507.3");
    expect(confirmLine(b({ side: "sell", state: "cancelled", note: "its stop was hit first" }))).toBe("SELL 48,862.5 cancelled: its stop was hit first");
    expect(confirmLine(b({ state: "closed", r: -1.1 }))).toBe("BUY ended −1.10R");
  });
  it("puts both results side by side and checks the settings", () => {
    expect(confirmRecord(b(null).record)).toBe("3 watched, 1 cancelled. With confirmation: 2 finished, −1.3R. STRONG alone: 2 finished, +0.4R.");
    expect([okConfirm(60, 30), okConfirm(49, 30), okConfirm(60, 4), okConfirm(60, 30.5), okConfirm(NaN, 30)]).toEqual([true, false, false, false, false]);
  });
});
