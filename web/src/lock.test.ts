import { describe, expect, it } from "vitest";
import { lastSeen, shouldLock } from "./lock";

const MIN = 60_000;
describe("idle lock", () => {
  it("locks after an hour without a click or key, not before", () => {
    expect(shouldLock(0, 59 * MIN, 60)).toBe(false);
    expect(shouldLock(0, 60 * MIN, 60)).toBe(true);
  });
  it("another tab in use keeps this one unlocked", () => {
    const now = 100 * MIN;
    expect(shouldLock(lastSeen(0, String(90 * MIN), now), now, 60)).toBe(false);
    expect(shouldLock(lastSeen(0, null, now), now, 60)).toBe(true);
    // rubbish, or a time in the future, never holds the lock off
    expect(lastSeen(5, "x", now)).toBe(5);
    expect(lastSeen(5, String(now + MIN), now)).toBe(5);
  });
});
