import { expect, test } from "@playwright/test";
import { login, markPrice, nav, watchErrors } from "./helpers";

test("phone layout: login, dashboard, trade ticket, no sideways scrolling", async ({ page }) => {
  const errs = watchErrors(page);
  await login(page);
  await expect(page.getByRole("button", { name: "Kill switch" }).first()).toBeVisible();
  const overflow = async () =>
    page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(await overflow()).toBeLessThanOrEqual(1);
  await page.evaluate(() => localStorage.setItem("ta.trade.view", "advanced"));
  await nav(page, "Trade");
  await markPrice(page);
  // phones: one section at a time; the sticky Buy bar opens the ticket
  await expect(page.getByRole("tab", { name: "Chart" })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByRole("button", { name: /Review buy order/ })).toBeHidden();
  await page.locator(".ts-mbar").getByRole("button", { name: "Sell / Short" }).click();
  await expect(page.getByRole("tab", { name: "Trade" })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByRole("button", { name: /Review sell order/ })).toBeVisible();
  expect(await overflow()).toBeLessThanOrEqual(1);
  // tables scroll inside their card, not the page
  await nav(page, "History");
  expect(await overflow()).toBeLessThanOrEqual(1);
  errs.check();
});

test("installable: manifest, icons, service worker scope", async ({ page, request }) => {
  const m = await request.get("/app/manifest.webmanifest");
  expect(m.headers()["content-type"]).toContain("application/manifest+json");
  const manifest = await m.json();
  expect(manifest).toMatchObject({ start_url: "/app/", scope: "/app/", display: "standalone" });
  for (const icon of manifest.icons as { src: string }[]) expect((await request.get(icon.src)).ok()).toBeTruthy();
  expect((await request.get("/app/apple-touch-icon.png")).ok()).toBeTruthy();
  const sw = await request.get("/app/sw.js");
  expect(sw.headers()["service-worker-allowed"]).toBe("/app/");
  await page.goto("/app/");
  await expect(page.locator('link[rel="manifest"]')).toHaveAttribute("href", "/app/manifest.webmanifest");
  // Sent with cookies, so it still loads behind Cloudflare Access.
  await expect(page.locator('link[rel="manifest"]')).toHaveAttribute("crossorigin", "use-credentials");
});

test("quick trade: LONG sheet, hold to confirm, position card, close", async ({ page }) => {
  const errs = watchErrors(page);
  await login(page);
  await page.evaluate(() => localStorage.setItem("ta.trade.view", "quick"));
  await nav(page, "Trade");
  await expect(page.locator(".qt-big")).not.toHaveText("—");
  await page.locator(".qt-bar .buy").click();
  const hold = page.locator(".qt-hold");
  await expect(hold).toBeEnabled();
  const box = await hold.boundingBox();
  if (!box) throw new Error("no hold button");
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down();
  await page.waitForTimeout(1200);
  await page.mouse.up();
  await expect(page.getByText(/Placed ✓/).first()).toBeVisible();
  await expect(page.locator(".qt-pos-head")).toContainText("LONG");
  await page.locator(".qt-actions").getByRole("button", { name: "Close", exact: true }).click();
  await expect(page.getByText(/No BTCUSD position/)).toBeVisible({ timeout: 15_000 });
  // Advanced switches to the full screen and back
  await page.getByRole("button", { name: "Advanced" }).click();
  await expect(page.getByRole("tab", { name: "Chart" })).toBeVisible();
  await page.getByRole("button", { name: /Quick trade/ }).click();
  await expect(page.locator(".qt-bar")).toBeVisible();
  errs.check();
});
