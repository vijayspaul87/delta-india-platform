import { expect, test } from "@playwright/test";
import { login, markPrice, nav, watchErrors } from "./helpers";

test("phone layout: login, dashboard, trade ticket, no sideways scrolling", async ({ page }) => {
  const errs = watchErrors(page);
  await login(page);
  await expect(page.getByRole("button", { name: "Kill switch" }).first()).toBeVisible();
  const overflow = async () =>
    page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(await overflow()).toBeLessThanOrEqual(1);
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
