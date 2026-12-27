import { expect, test } from "@playwright/test";
import { login } from "./helpers";

test("bot card: a long loss, in dollars and rupees, stays inside its box", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await login(page);
  await page.route("**/bot?limit=30", async (r) => {
    const b = await (await r.fetch()).json();
    for (const m of ["paper", "live"]) Object.assign(b[m], { total_pnl: "-2789.97", today_pnl: "-1234.56", closed: 46, wins: 17 });
    await r.fulfill({ json: b });
  });
  await page.goto("/app/settings/account");
  await page.getByLabel("USD to INR rate").fill("85");
  await page.getByRole("button", { name: "Save rate" }).click();
  await page.goto("/app/");
  const tiles = page.getByTestId("bot-tiles");
  await expect(tiles).toContainText("$2,789.97");
  await expect(tiles).toContainText("2,37,147");
  for (const width of [1440, 1280, 1100]) {
    await page.setViewportSize({ width, height: 900 });
    const out = await tiles.locator("> div").evaluateAll((boxes) =>
      boxes.flatMap((b) =>
        [...b.children].filter((c) => c.scrollWidth > b.clientWidth || c.getClientRects().length > 1 || c.getBoundingClientRect().right > b.getBoundingClientRect().right).map((c) => c.textContent),
      ),
    );
    expect(out, `at ${width} px`).toEqual([]);
    expect(await tiles.evaluate((t) => t.scrollWidth <= t.clientWidth)).toBe(true);
  }
});
