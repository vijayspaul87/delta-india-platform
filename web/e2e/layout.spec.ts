// Controls side by side share one height (buttons, link-buttons, pickers, text boxes, the clock):
// every screen, on a wide screen and a phone, in the HUD look and the default one.
import { expect, test } from "@playwright/test";
import { login } from "./helpers";

const PAGES = [
  "/app/",
  "/app/trade/BTCUSD",
  "/app/positions",
  "/app/orders",
  "/app/history",
  "/app/journal",
  "/app/news",
  "/app/bot",
  "/app/jarvis",
  "/app/server",
  "/app/commands",
  "/app/multichart",
  "/app/strategies",
  "/app/risk",
  "/app/audit",
  "/app/settings",
  "/app/chart/BTCUSD?res=7m",
  "/app/multichart/full",
];
const RUNS: [string, number, number, string][] = [
  ["wide, HUD", 1400, 860, "astral-nebula"],
  ["phone, default", 412, 860, "black"],
];

for (const [name, w, h, theme] of RUNS)
  test(`layout: controls in a row share one height (${name})`, async ({
    page,
  }) => {
    test.setTimeout(180_000);
    await page.setViewportSize({ width: w, height: h });
    await page.addInitScript((t) => localStorage.setItem("ta.theme", t), theme);
    await login(page);
    const out: string[] = [];
    for (const p of PAGES) {
      await page.goto(p);
      await page.waitForTimeout(800);
      const res = await page.evaluate(() => {
        const sel =
          "button, a.button, select, .clock, input:not([type=checkbox]):not([type=radio]):not([type=range])";
        const els = [...document.querySelectorAll<HTMLElement>(sel)].filter(
          (e) => {
            const r = e.getBoundingClientRect();
            return (
              r.width > 0 &&
              r.height > 0 &&
              getComputedStyle(e).visibility !== "hidden" &&
              !e.closest("table, .chart, .rail, .chart-rail, [role=menu]")
            );
          },
        );
        const groups = new Map<Element, HTMLElement[]>();
        for (const e of els) {
          const p = e.parentElement!;
          (groups.get(p) ?? groups.set(p, []).get(p)!).push(e);
        }
        const bad: string[] = [];
        for (const [par, list] of groups) {
          if (list.length < 2) continue;
          const rows = new Map<number, HTMLElement[]>();
          for (const e of list) {
            const r = e.getBoundingClientRect();
            const k = Math.round((r.top + r.height / 2) / 6);
            (rows.get(k) ?? rows.set(k, []).get(k)!).push(e);
          }
          for (const row of rows.values()) {
            if (row.length < 2) continue;
            const hs = row.map((e) =>
              Math.round(e.getBoundingClientRect().height),
            );
            if (Math.max(...hs) - Math.min(...hs) > 2)
              bad.push(
                `${(par as HTMLElement).className || par.tagName}: ` +
                  row
                    .map(
                      (e, i) =>
                        `${(e.textContent || (e as HTMLInputElement).placeholder || e.getAttribute("aria-label") || e.tagName).trim().slice(0, 14)}=${hs[i]}`,
                    )
                    .join(" | "),
              );
          }
        }
        return bad;
      });
      for (const b of res) out.push(`${p} :: ${b}`);
    }
    expect(out, out.join("\n")).toEqual([]);
  });
