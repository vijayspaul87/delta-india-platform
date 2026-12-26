// Screens stay smooth: nothing jumps while a page fills, no blurred cards (they made scrolling slow
// and trapped pop-ups), the selected tab can be seen. On a wide screen and a phone.
import { expect, test } from "@playwright/test";
import { login } from "./helpers";

for (const [name, width, height] of [["wide", 1400, 900], ["phone", 412, 860]] as const)
  test(`smooth: pages do not jump while they load (${name})`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    await page.addInitScript(() => {
      localStorage.setItem("ta.theme", "astral-pulsar");
      const w = window as unknown as { __jump: number };
      w.__jump = 0;
      new PerformanceObserver((l) => {
        for (const e of l.getEntries() as unknown as { value: number; hadRecentInput: boolean }[])
          if (!e.hadRecentInput) w.__jump += e.value;
      }).observe({ type: "layout-shift", buffered: true });
    });
    await login(page);
    for (const p of ["", "bot", "risk", "jarvis", "strategies", "settings", "review"]) {
      await page.goto("/app/" + p);
      await page.waitForTimeout(1200);
      const jump = await page.evaluate(() => (window as unknown as { __jump: number }).__jump);
      expect(jump, `/${p} jumps while loading`).toBeLessThan(0.1); // the web's "good" limit
    }
    await page.goto("/app/bot");
    const on = page.getByRole("tab", { name: "Overview" });
    const bg = (l: typeof on) => l.evaluate((e) => getComputedStyle(e).backgroundColor);
    expect(await bg(on)).not.toBe(await bg(page.getByRole("tab", { name: "Trades", exact: true })));
    const blurred = await page.evaluate(
      () => [...document.querySelectorAll(".card, header.top")].filter((e) => getComputedStyle(e).backdropFilter !== "none").length,
    );
    expect(blurred).toBe(0);
  });

test("simple: seldom used pages behind More, stopped bots folded away", async ({ page }) => {
  await page.route(/\/strategies$/, async (route) => {
    const r = await route.fetch();
    const all = (await r.json()) as { name: string; paused: boolean }[];
    await route.fulfill({ response: r, json: all.map((s) => (s.name === "mtf_trend" ? { ...s, paused: true } : s)) });
  });
  await page.setViewportSize({ width: 1500, height: 900 });
  await login(page);
  const menu = page.locator("nav.nav");
  await expect(menu.getByRole("link", { name: "Risk", exact: true })).toBeVisible();
  await expect(menu.getByRole("link", { name: "Audit", exact: true })).toBeHidden();
  await menu.getByRole("button", { name: "More" }).click();
  await expect(menu.getByRole("link", { name: "Audit", exact: true })).toBeVisible();
  await menu.getByRole("link", { name: "Strategies", exact: true }).click();
  await expect(menu.getByRole("link", { name: "Strategies", exact: true })).toBeVisible(); // the open page stays shown
  await expect(menu.getByRole("link", { name: "Audit", exact: true })).toBeHidden();
  await expect(page.getByTestId("strategy-ob_zones_7m")).toBeVisible();
  await expect(page.getByTestId("strategy-mtf_trend")).toBeHidden();
  await page.getByRole("button", { name: /Show \d+ stopped/ }).click();
  await expect(page.getByTestId("strategy-mtf_trend")).toBeVisible();
});
