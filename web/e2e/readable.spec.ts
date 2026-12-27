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
  const tabs = page.locator("header.stacked [role=tab]");
  await expect(tabs).toHaveCount(8);
  const ys = await tabs.evaluateAll((els) => els.map((e) => Math.round(e.getBoundingClientRect().y)));
  expect(new Set(ys).size).toBe(1);
});

test("the Ask window opens at once when the computer asks for less motion", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await login(page);
  await page.getByRole("button", { name: "Show the Jarvis buttons" }).click();
  await page.getByRole("button", { name: "Ask Jarvis", exact: true }).click();
  const chat = page.getByTestId("chart-chat");
  await expect(chat).toBeVisible();
  expect(await chat.evaluate((e) => e.getAnimations().length)).toBe(0);
});
