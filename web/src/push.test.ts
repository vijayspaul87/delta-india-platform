import { afterEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn(), del: vi.fn() }));
vi.mock("./api", () => api);
import { getPnl, pairLink, phoneName, pnlLine } from "./push";

const at = () => "14:05";

afterEach(() => vi.unstubAllGlobals());

describe("the lock-screen P&L", () => {
  it("says in words whether it works", () => {
    expect(pnlLine({ mode: "off" }, at)).toContain("choose what to show here");
    expect(pnlLine({ mode: "amounts" }, at)).toContain("Sending the first one");
    expect(pnlLine({ mode: "amounts", sent_at: "x", open: true }, at)).toBe(
      "Last sent 14:05. Updates every minute.",
    );
    expect(pnlLine({ mode: "sign", sent_at: "x", open: false }, at)).toContain("No open position now");
    expect(pnlLine({ mode: "sign", sent_at: "x", error: "HTTP 403" }, at)).toContain("HTTP 403");
  });

  it("signs a device up again when the server no longer knows it", async () => {
    const sub = { endpoint: "https://p.example/a", toJSON: () => ({ endpoint: "https://p.example/a" }) };
    vi.stubGlobal("navigator", {
      serviceWorker: { getRegistration: async () => ({ pushManager: { getSubscription: async () => sub } }) },
    });
    vi.stubGlobal("window", { PushManager: 1, Notification: 1 });
    api.get.mockResolvedValueOnce({ mode: null }).mockResolvedValueOnce({ mode: "off" });
    expect(await getPnl()).toEqual({ mode: "off" });
    expect(api.post).toHaveBeenCalledWith("/push/subscribe", { endpoint: "https://p.example/a" });
  });
});

describe("the live P&L app", () => {
  it("names the phone and makes a link only that app can open", () => {
    expect(phoneName("Mozilla/5.0 (Linux; Android 16; CPH2581) Chrome/140")).toBe("CPH2581");
    expect(phoneName("Mozilla/5.0 (Linux; Android 10; K) Chrome/140")).toBe("Android phone");
    expect(pairLink("https://a.b/inbound/phone/pnl", "k-_1")).toBe(
      "intent://pair?u=https%3A%2F%2Fa.b%2Finbound%2Fphone%2Fpnl&t=k-_1#Intent;scheme=tradearena-live;package=in.co.tradearena.live;end",
    );
  });
});
