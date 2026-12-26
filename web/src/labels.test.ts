import type { SeriesMarker, Time, UTCTimestamp } from "lightweight-charts";
import { expect, it } from "vitest";
import { LabelSlots, thinLabels } from "./indicator/labels";

it("prints a name in the first free place, or not at all", () => {
  const s = new LabelSlots();
  s.begin([0, 0, 50, 20]);
  expect(s.place([[10, 5], [60, 5]], 30, 10, 200, 100)).toEqual([60, 5]);
  expect(s.place([[70, 8], [60, 40]], 30, 10, 200, 100)).toEqual([60, 40]);
  expect(s.place([[190, 5], [60, -3], [65, 6]], 30, 10, 200, 100)).toBeNull(); // cut off, or taken
  s.begin();
  expect(s.place([[10, 5]], 30, 10, 200, 100)).toEqual([10, 5]);
});

it("keeps the signal's words, then the newest; the others stay as marks", () => {
  const m = (t: number, text: string, position: "aboveBar" | "belowBar" = "aboveBar") =>
    ({ time: t as UTCTimestamp, text, position, shape: "square", color: "#fff" }) as SeriesMarker<Time>;
  const out = thinLabels([m(0, "BOS↑"), m(50, "SELL 2/3"), m(60, "CHoCH↑"), m(60, "BUY 1/3", "belowBar"), m(300, "BOS↑"), m(350, "$")], 100);
  expect(out.map((x) => x.text)).toEqual(["", "SELL 2/3", "", "BUY 1/3", "", "$"]);
});
