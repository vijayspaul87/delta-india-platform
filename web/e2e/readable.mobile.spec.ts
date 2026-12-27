import { expect, test } from "@playwright/test";
import { hardToRead } from "./contrast";
import { login } from "./helpers";

test("phone: readable LONG / SHORT, no stars behind the price, rows a thumb can hit", async ({ page }) => {
  await login(page);
  await page.evaluate(() => {
    localStorage.setItem("ta.theme", "astral-pulsar");
    localStorage.setItem("ta.trade.view", "quick");
  });
  await page.goto("/app/trade/BTCUSD");
  await expect(page.locator(".qt-bar .buy")).toHaveCSS("color", "rgb(4, 16, 11)");
  await expect(page.locator(".qt-bar .sell")).toHaveCSS("color", "rgb(13, 2, 4)");
  await expect(page.locator(".qt-pills button.on")).toHaveCSS("color", "rgb(4, 20, 0)");
  expect((await hardToRead(page)).bad).toEqual([]);
  // KILL SWITCH on the top line, whole, on a narrow phone too
  for (const width of [390, 375, 360]) {
    await page.setViewportSize({ width, height: 800 });
    const k = (await page.locator("button.kill").first().boundingBox())!;
    expect(k.y, `${width}`).toBeLessThan(40);
    expect(k.x + k.width, `${width}`).toBeLessThanOrEqual(width);
  }
  // opaque: the sky picture does not show through
  await expect(page.locator(".qt-price")).toHaveCSS("background-color", /^rgb\(/);
  await page.goto("/app/risk");
  const rows = page.locator("label:has(> input[type=checkbox]:first-child):visible");
  await expect(rows.first()).toBeVisible();
  for (const b of await rows.evaluateAll((els) => els.map((e) => ({ h: e.getBoundingClientRect().height, box: e.querySelector("input")!.getBoundingClientRect().width })))) {
    expect(b.h).toBeGreaterThanOrEqual(44);
    expect(b.box).toBe(22);
  }
});
