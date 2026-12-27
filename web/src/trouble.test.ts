import { describe, expect, it } from "vitest";
import { trouble } from "./trouble";

const up = { ts: 1 };
const ok = { execution: up, risk: up, reconciliation: up };
const at = (o: Partial<Parameters<typeof trouble>[0]>) =>
  trouble({ connected: true, since: 0, priceAt: 1_000_000, health: ok, ...o }, 1_000_000)?.text ?? null;

describe("the trouble line", () => {
  it("says nothing while all is well, or while the page is still connecting", () => {
    expect(at({})).toBeNull();
    expect(at({ connected: false, since: 997_000 })).toBeNull();
    expect(at({ health: {} })).toBeNull(); // no health report yet
    expect(at({ since: 990_000, priceAt: null })).toBeNull(); // just connected, no price yet
  });
  it("a lost connection, with how long", () => {
    expect(at({ connected: false, since: 970_000 })).toMatch(/^Not connected for 30 s\. Prices and positions may be old/);
    expect(at({ connected: false, since: 700_000 })).toMatch(/for 5 min/);
  });
  it("connected but no price arrives", () => {
    expect(at({ priceAt: 930_000 })).toMatch(/^No new price for 70 s/);
    expect(at({ priceAt: null, since: 880_000 })).toMatch(/^No new price for 2 min/);
  });
  it("names the money agent that stopped; trading switched off is a softer note", () => {
    expect(at({ health: { ...ok, execution: null } })).toMatch(/Execution is not running/);
    expect(at({ health: { ...ok, risk: null } })).toMatch(/Risk is not running/);
    expect(at({ health: { ...ok, reconciliation: null } })).toMatch(/account check is not running/);
    expect(trouble({ connected: true, since: 0, priceAt: 1e6, health: { ...ok, risk: null, execution: null } }, 1e6)).toMatchObject({
      tone: "warn",
      text: expect.stringMatching(/^Trading is off/),
    });
  });
});
