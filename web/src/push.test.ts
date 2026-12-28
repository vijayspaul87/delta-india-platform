import { afterEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn(), del: vi.fn() }));
vi.mock("./api", () => api);
import { getPnl, pnlLine } from "./push";

const at = () => "14:05";

afterEach(() => vi.unstubAllGlobals());

describe("the lock-screen P&L", () => {
  it("says in words whether it works", () => {
    expect(pnlLine({ mode: "off" }, at)).toContain("choose what to show here");
    expect(pnlLine({ mode: "amounts" }, at)).toContain("Sending the first one");
    expect(pnlLine({ mode: "amounts", sent_at: "x", open: true }, at)).toBe(
      "Last sent 14:05. Updates at most every 5 minutes.",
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
