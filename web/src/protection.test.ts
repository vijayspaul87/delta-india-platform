import { describe, expect, it } from "vitest";
import { protection } from "./calc";

const o = (p: Record<string, unknown>) =>
  ({
    symbol: "BTCUSD",
    side: "buy",
    stop_order_type: null,
    stop_price: null,
    limit_price: null,
    reduce_only: true,
    state: "open",
    ...p,
  }) as never;

describe("position protection", () => {
  it("reads bracket legs for a short", () => {
    const p = protection(
      "BTCUSD",
      -100,
      [
        o({ stop_order_type: "stop_loss_order", stop_price: "47869.5" }),
        o({ stop_order_type: "take_profit_order", stop_price: "47100" }),
        o({
          side: "sell",
          stop_order_type: "stop_loss_order",
          stop_price: "1",
        }), // wrong side
        o({
          symbol: "ETHUSD",
          stop_order_type: "stop_loss_order",
          stop_price: "3100",
        }),
      ],
      47466,
    );
    expect(p).toEqual({ sl: 47869.5, tp: 47100, slCount: 1, tpCount: 1 });
  });
  it("classifies plain reduce-only stops and limit exits for a long, nearest wins", () => {
    const p = protection(
      "BTCUSD",
      2,
      [
        o({ side: "sell", stop_price: "49000" }),
        o({ side: "sell", stop_price: "49500" }),
        o({ side: "sell", limit_price: "52000" }),
        o({ side: "sell", stop_price: "51000" }),
      ],
      50000,
    );
    expect(p).toEqual({ sl: 49500, tp: 51000, slCount: 2, tpCount: 2 });
  });
  it("nothing when flat or unprotected", () => {
    expect(protection("BTCUSD", 0, [], 1).sl).toBeNull();
    expect(
      protection(
        "BTCUSD",
        1,
        [o({ side: "sell", limit_price: "100", reduce_only: false })],
        50,
      ).tp,
    ).toBeNull();
  });
});
