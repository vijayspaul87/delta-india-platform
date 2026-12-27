import { expect, test } from "@playwright/test";
import { hardToRead } from "./contrast";
import { login } from "./helpers";

test("every coloured or selected button is readable in every theme", async ({ page }) => {
  await login(page);
  const bad: string[] = [];
  for (const path of ["/app/chart/BTCUSD?res=7m", "/app/", "/app/trade/BTCUSD", "/app/bot", "/app/jarvis"]) {
    await page.goto(path);
    // the page itself is up, not just the top bar
    const own = path.includes("/chart/") ? ".co-buy" : "main :is([aria-selected=true], button.primary, button.on)";
    await expect(page.locator(own).filter({ visible: true }).first()).toBeVisible();
    const r = await hardToRead(page);
    expect(r.checked, path).toBeGreaterThan(14);
    bad.push(...r.bad.map((b) => `${path} ${b}`));
  }
  expect(bad).toEqual([]);
});

test("LONG, SHORT and the Ask window: readable, easy to press, grows from its button", async ({ page }) => {
  await login(page);
  await page.evaluate(() => localStorage.setItem("ta.theme", "astral-pulsar"));
  await page.goto("/app/chart/BTCUSD?res=7m");
  // dark words on the lime and pink buttons
  for (const [cls, colour] of [[".co-buy", "rgb(4, 16, 11)"], [".co-sell", "rgb(13, 2, 4)"]] as const)
    await expect(page.locator(cls).first()).toHaveCSS("color", colour);
  // the window grows out of the button that was pressed, once, then stays put
  await page.evaluate(() => {
    const real = Element.prototype.animate;
    Element.prototype.animate = function (k, o) {
      (window as unknown as { grew: string[] }).grew = [this.className, JSON.stringify(k), JSON.stringify(o)];
      return real.call(this, k, o);
    };
  });
  await page.getByRole("button", { name: "Show the Jarvis buttons" }).click();
  await page.getByRole("button", { name: "Ask Jarvis about this chart" }).click();
  await expect(page.getByTestId("chart-chat")).toBeVisible();
  const grew = await page.evaluate(() => (window as unknown as { grew?: string[] }).grew);
  expect(grew?.[0]).toContain("chart-chat");
  expect(grew?.[2]).toContain("240");
  // the dashboard: the leaderboard's filters share one line, no button lost
  await page.goto("/app/");
  const tabs = page.locator(".card:has([data-testid=bot-leaderboard]) header.stacked [role=tab]");
  await expect(tabs).toHaveCount(8);
  // polled: the row settles once the page's font is in
  const lines = () => tabs.evaluateAll((els) => new Set(els.map((e) => Math.round(e.getBoundingClientRect().y))).size);
  await expect.poll(lines).toBe(1);
});

test("the Ask window opens at once when the computer asks for less motion", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await login(page);
  await page.getByRole("button", { name: "Ask Jarvis", exact: true }).click(); // no chart: at once
  const chat = page.getByTestId("chart-chat");
  await expect(chat).toBeVisible();
  expect(await chat.evaluate((e) => e.getAnimations().length)).toBe(0);
});

test("one Ask button and one Claude usage pill, whatever the width", async ({ page }) => {
  await login(page);
  const ask = page.getByRole("button", { name: "Ask Jarvis", exact: true });
  const seen = () =>
    page.evaluate(() => [...document.querySelectorAll(".ai-spend")].filter((e) => e.getClientRects().length).length);
  for (const width of [1440, 1200, 900]) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/app/");
    await expect.poll(seen, `${width}`).toBe(1);
    await ask.click(); // no menu in between: the window opens, and nothing doubles
    await expect(page.getByTestId("chart-chat")).toBeVisible();
    await expect(page.locator("button", { hasText: "💬" })).toHaveCount(1);
    expect(await seen(), `${width}`).toBe(1);
    await ask.click(); // again: it closes
    await expect(page.getByTestId("chart-chat")).toHaveCount(0);
  }
  // a chart has two choices, so there the button opens a menu; the usage is still shown once
  await page.setViewportSize({ width: 1600, height: 900 });
  await page.goto("/app/chart/BTCUSD?res=15m");
  await page.getByRole("button", { name: "Show the Jarvis buttons" }).click();
  await expect(page.getByRole("button", { name: "Ask Jarvis about this chart" })).toBeVisible();
  await expect.poll(seen).toBe(1);
  // tapped before the page's own pill has loaded: the floating one makes way for it
  await page.route("**/jarvis/budget", async (r) => {
    await new Promise((ok) => setTimeout(ok, 1500));
    await r.continue();
  });
  await page.reload();
  await page.getByRole("button", { name: "Show the Jarvis buttons" }).click();
  await page.waitForTimeout(2500);
  await expect.poll(seen).toBe(1);
});
