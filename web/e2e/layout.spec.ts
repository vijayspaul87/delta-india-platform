// Controls side by side share one height and one line (buttons, link-buttons, pickers, text
// boxes, the clock; none sits lower than the others): every screen, on a wide screen and a phone, in the HUD look and the default one.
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
  "/app/review",
  "/app/risk",
  "/app/audit",
  "/app/settings",
  "/app/chart/BTCUSD?res=7m",
  "/app/chart/BTCUSD?res=1m&full=1",
  "/app/multichart/full",
];
const RUNS: [string, number, number, string][] = [
  ["wide, HUD", 1400, 860, "astral-nebula"],
  ["phone, default", 412, 860, "black"],
  ["phone, light", 412, 860, "paper"],
];

for (const [name, w, h, theme] of RUNS)
  test(`layout: controls in a row share one height and line (${name})`, async ({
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
          // a row: boxes that overlap each other top to bottom (a box a little lower is
          // still in the row, so it is compared)
          const rows: HTMLElement[][] = [];
          let bottom = -Infinity;
          const byTop = [...list].sort(
            (a, b) => a.getBoundingClientRect().top - b.getBoundingClientRect().top,
          );
          for (const e of byTop) {
            const r = e.getBoundingClientRect();
            if (r.top >= bottom - 4 || rows.length === 0) rows.push([]);
            rows[rows.length - 1]!.push(e);
            bottom = Math.max(r.top >= bottom - 4 ? r.bottom : bottom, r.bottom);
          }
          for (const row of rows) {
            if (row.length < 2) continue;
            const hs = row.map((e) =>
              Math.round(e.getBoundingClientRect().height),
            );
            const tops = row.map((e) => e.getBoundingClientRect().top);
            if (
              Math.max(...hs) - Math.min(...hs) > 2 ||
              Math.max(...tops) - Math.min(...tops) > 1
            )
              bad.push(
                `${(par as HTMLElement).className || par.tagName}: ` +
                  row
                    .map(
                      (e, i) =>
                        `${(e.textContent || (e as HTMLInputElement).placeholder || e.getAttribute("aria-label") || e.tagName).trim().slice(0, 14)}=${hs[i]}@${Math.round(tops[i]!)}`,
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

test("text size: the top bar's picker makes the text bigger, and it is kept", async ({ page }) => {
  await page.setViewportSize({ width: 1400, height: 860 });
  await login(page);
  const size = () => page.evaluate(() => parseFloat(getComputedStyle(document.body).fontSize));
  const before = await size();
  await page.getByLabel("Text size", { exact: true }).selectOption({ label: "Text: Largest" });
  expect(await size()).toBeCloseTo(before * 1.45, 1);
  await page.reload();
  const kill = (await page.getByRole("button", { name: /kill switch/i }).first().boundingBox())!;
  expect(kill.x + kill.width).toBeLessThanOrEqual(1400); // still whole, on one line
  expect(kill.height).toBeLessThan(40);
  expect(await size()).toBeCloseTo(before * 1.45, 1);
});
