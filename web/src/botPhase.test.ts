import { describe, expect, it } from "vitest";
import { type BotPhase, dotAt, nowLine } from "./botPhase";

const bot = (o: Partial<BotPhase>) => ({ phase: "trade", done: 0, need: 30, card: null, live: false, ...o }) as BotPhase;

describe("a bot's place on the ring", () => {
  it("moves with its trades but never onto the next phase by itself", () => {
    expect(dotAt(bot({}))).toBe(0);
    expect(dotAt(bot({ done: 15 }))).toBeCloseTo(0.106, 3);
    expect(dotAt(bot({ done: 300 }))).toBeLessThan(0.25);
    expect(dotAt(bot({ phase: "check", need: 1 }))).toBe(0.25);
    expect(dotAt(bot({ phase: "prove", done: 10, need: 10 }))).toBeLessThan(1);
    expect(dotAt(bot({ phase: "off" }))).toBeNull();
  });
  it("says where it is in words", () => {
    expect(nowLine(bot({ done: 12 }))).toBe("Collecting paper trades: 12 of 30");
    expect(nowLine(bot({ phase: "prove", done: 3, need: 10 }))).toBe("Proving its paper setting: 3 of 10 trades");
    expect(nowLine(bot({ phase: "prove", card: { id: 1, title: "x" } }))).toBe("Waiting for your OK");
    expect(nowLine(bot({ phase: "off" }))).toBe("Switched off");
  });
});
