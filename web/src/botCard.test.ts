// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { tradeLive } from "./pages/Bot";

const long = {
  side: "buy" as const,
  entry: "100",
  stop_loss: "90",
  take_profit: "120",
  risk_usd: "5",
};
const short = {
  side: "sell" as const,
  entry: "100",
  stop_loss: "110",
  take_profit: "80",
  risk_usd: "5",
};

describe("open bot trade, live", () => {
  it("long: R, dollars from the trade's risk, place between stop and target", () => {
    expect(tradeLive(long, 100)).toEqual({ r: 0, usd: 0, progress: 1 / 3 });
    const up = tradeLive(long, 110);
    expect(up.r).toBe(1);
    expect(up.usd).toBe(5);
    expect(up.progress).toBeCloseTo(2 / 3);
    expect(tradeLive(long, 90).usd).toBe(-5);
  });

  it("short: falling price is profit", () => {
    const t = tradeLive(short, 90);
    expect(t.r).toBe(1);
    expect(t.usd).toBe(5);
    expect(t.progress).toBeCloseTo(2 / 3);
    expect(tradeLive(short, 105).usd).toBe(-2.5);
  });

  it("the marker stays on the bar past the stop or target", () => {
    expect(tradeLive(long, 200).progress).toBe(1);
    expect(tradeLive(long, 50).progress).toBe(0);
  });
});

describe("SL -> TP bar", () => {
  it("puts the price marker and the entry tick in the right place, long and short", async () => {
    const { createElement } = await import("react");
    const { createRoot } = await import("react-dom/client");
    const { act } = await import("react");
    const { RangeBar, rMultiple } = await import("./components/RangeBar");
    const div = document.createElement("div");
    const root = createRoot(div);
    const f = (v: number) => String(v);
    (
      globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }
    ).IS_REACT_ACT_ENVIRONMENT = true;
    await act(async () =>
      root.render(
        createElement(RangeBar, {
          dir: 1,
          entry: 100,
          sl: 90,
          tp: 120,
          price: 110,
          fmt: f,
        }),
      ),
    );
    expect(
      (div.querySelector(".bot-range-bar i") as HTMLElement).style.left,
    ).toBe("66.6667%");
    expect(
      (div.querySelector(".bot-range-bar em") as HTMLElement).style.left,
    ).toBe("33.3333%");
    expect(div.textContent).toContain("SL 90");
    expect(div.textContent).toContain("TP 120");
    await act(async () =>
      root.render(
        createElement(RangeBar, {
          dir: -1,
          entry: 100,
          sl: 110,
          tp: 80,
          price: null,
          fmt: f,
        }),
      ),
    );
    expect(div.querySelector(".bot-range-bar i")).toBeNull();
    expect(div.textContent).toContain("—");
    act(() => root.unmount());
    expect(rMultiple(1, 100, 90, 115)).toBe(1.5);
    expect(rMultiple(-1, 100, 110, 105)).toBe(-0.5);
    expect(rMultiple(1, 100, null, 115)).toBeNull();
  });
});
