import { expect, test } from "@playwright/test";
import { answerStepUp, expireStepUp, login, markPrice, nav, watchErrors } from "./helpers";
test("phone layout: login, dashboard, trade ticket, no sideways scrolling", async ({ page }) => {
    const errs = watchErrors(page);
    await login(page);
    await expect(page.getByRole("button", { name: "Kill switch" }).first()).toBeVisible();
    const overflow = async () => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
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
    for (const icon of manifest.icons)
        expect((await request.get(icon.src)).ok()).toBeTruthy();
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
    if (!box)
        throw new Error("no hold button");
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
test("risk refusal shows the reason and the fix (quick sheet)", async ({ page }) => {
    const errs = watchErrors(page);
    await login(page);
    const put = (data, n) => page.request.put("/risk-limits?symbol=BTCUSD", {
        data,
        headers: { origin: new URL(page.url()).origin, "idempotency-key": `e2e-${Date.now()}-${n}` },
    });
    // a default size above the max order size (tightening needs no step-up)
    expect((await put({ max_order_size: "2" }, "a")).ok()).toBeTruthy();
    try {
        await page.evaluate(() => localStorage.setItem("ta.trade.view", "quick"));
        await nav(page, "Trade");
        await page.locator(".qt-bar .buy").click();
        await page.getByLabel("Size (lots)", { exact: true }).fill("5");
        const fixes = page.getByTestId("risk-fixes");
        await expect(fixes).toContainText("Too large for your limits");
        await expect(page.locator(".qt-hold")).toBeDisabled();
        await page.getByLabel("Size (lots)", { exact: true }).fill("1");
        await expect(fixes).toBeHidden();
        await expect(page.locator(".qt-hold")).toBeEnabled();
    }
    finally {
        await expireAndRestore(page, put);
    }
    errs.check();
});
/** Raising a limit back needs step-up: answer it through the test hook first. */
async function expireAndRestore(page, put) {
    const code = (await (await page.request.get("/__e2e__/totp")).json()).code;
    await page.request.post("/auth/step-up", {
        data: { code },
        headers: { origin: new URL(page.url()).origin, "idempotency-key": `e2e-${Date.now()}-s` },
    });
    expect((await put({ max_order_size: "500" }, "b")).ok()).toBeTruthy();
}
test("bot page: PAPER / LIVE is unmistakable", async ({ page }) => {
    const errs = watchErrors(page);
    await login(page);
    await nav(page, "Bot");
    await expect(page.locator(".bot-banner.big")).toContainText(/PAPER|OFF|LIVE/);
    await expect(page.locator(".bot-banner.big")).toContainText("PAPER");
    await expect(page.getByText("No orders are sent").first()).toBeVisible();
    // what runs, and whether its engine reports (the e2e server has no setups agent)
    await expect(page.getByTestId("running-now")).toContainText("Pullback (bot)");
    await expect(page.getByTestId("running-now")).toContainText("not running");
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(overflow).toBeLessThanOrEqual(1);
    errs.check();
});
test("bot: mode buttons, strategy settings, going live needs the code", async ({ page }) => {
    const errs = watchErrors(page);
    await login(page);
    await expireStepUp(page.request);
    await nav(page, "Bot");
    const modes = page.getByRole("group", { name: "Bot mode" });
    await modes.getByRole("button", { name: "OFF" }).click();
    await expect(page.locator(".bot-banner.big")).toContainText("OFF");
    await modes.getByRole("button", { name: "PAPER" }).click();
    await expect(page.locator(".bot-banner.big")).toContainText("PAPER");
    // strategy: change the pullback zone depth and save (paper: no code needed)
    await page.getByRole("tab", { name: "Strategies" }).click();
    await expect(page.getByText("OB bands (uses vj_bayes_ob)")).toBeVisible();
    await page.getByRole("button", { name: "Pullback settings" }).click();
    const zone = page.getByLabel("Pullback zone depth (x 5m ATR)");
    await zone.fill((await zone.inputValue()) === "0.8" ? "0.9" : "0.8"); // a real change
    await page.getByRole("button", { name: "Save settings" }).click();
    await expect(page.getByText("Strategy settings saved").first()).toBeVisible();
    // live: confirm, then the passkey / code check
    await page.getByRole("tab", { name: "Overview" }).click();
    await modes.getByRole("button", { name: "LIVE" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Go live" }).click();
    await answerStepUp(page);
    await expect(page.locator(".bot-banner.big")).toContainText("LIVE");
    await modes.getByRole("button", { name: "PAPER" }).click();
    await expect(page.locator(".bot-banner.big")).toContainText("PAPER");
    errs.check();
});
test("server page: figures, alarms, renewal date", async ({ page }) => {
    const errs = watchErrors(page);
    await login(page);
    await nav(page, "Server");
    await expect(page.getByTestId("server-alarms")).toBeVisible();
    await expect(page.getByText(/GB free of/).first()).toBeVisible();
    await page.getByLabel("Renewal date").fill("2027-01-05");
    await page.getByLabel("Provider").fill("Hostinger");
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect(page.getByText("Server renewal saved").first()).toBeVisible();
    await expect(page.getByText(/days left/).first()).toBeVisible();
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(overflow).toBeLessThanOrEqual(1);
    errs.check();
});
