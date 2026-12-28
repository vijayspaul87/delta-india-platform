import { readFileSync } from "node:fs";
import { expect, test, vi } from "vitest";

// the service worker as the phone runs it, with a fake registration
function worker() {
  const on: Record<string, (e: unknown) => void> = {};
  const log: string[] = [];
  const show = vi.fn((_title: string, _o: Record<string, unknown>) => {
    log.push("show");
    return Promise.resolve();
  });
  const old = { close: () => log.push("close") };
  const self = {
    addEventListener: (k: string, f: (e: unknown) => void) => (on[k] = f),
    registration: { showNotification: show, getNotifications: () => Promise.resolve([old]) },
  };
  new Function("self", readFileSync("public/sw.js", "utf8"))(self);
  const push = async (d: unknown) => {
    let p: unknown;
    on.push!({ data: { json: () => d }, waitUntil: (x: unknown) => (p = x) });
    await p;
  };
  return { push, show, log };
}

test("a P&L update takes the old one away and puts up a new, silent one", async () => {
  const w = worker();
  await w.push({ type: "pnl", title: "Open P&L +$5.00", body: "BTC long" });
  expect(w.log).toEqual(["close", "show"]);
  expect(w.show.mock.calls[0]![1]).toMatchObject({ tag: "pnl", silent: true, renotify: false });
});

test("the P&L the owner asked for sounds once; other alerts are untouched", async () => {
  const w = worker();
  await w.push({ type: "pnl", title: "x", body: "y", loud: true });
  expect(w.show.mock.calls[0]![1]).toMatchObject({ silent: false, renotify: true });
  await w.push({ title: "STRONG BUY", severity: "important", kind: "k" });
  expect(w.log).toEqual(["close", "show", "show"]);
});
