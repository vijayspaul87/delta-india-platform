import { expect, it } from "vitest";
import { keepable } from "./hooks";

it("never shows an old answer for money, limits or anything a form starts from", () => {
  for (const p of ["/positions", "/orders/open", "/pnl", "/market/quote/BTCUSD", "/market/products", "/risk-limits", "/risk-profiles",
    "/bracket-presets", "/strategies", "/bot", "/kill-switch", "/autopilot", "/jarvis", "/intents", "/fills", "/auth/me"])
    expect(keepable(p), p).toBe(false);
  for (const p of ["/stats/mine?days=90", "/bot/quality?days=30", "/market/candles?symbol=BTCUSD", "/news/calendar", "/positions/closed"])
    expect(keepable(p), p).toBe(true);
});
