import { expect, test, type Page } from "@playwright/test";
import {
  answerStepUp,
  expireStepUp,
  fakeOdds,
  login,
  markPrice,
  nav,
  watchErrors,
} from "./helpers";

test("phone layout: login, dashboard, trade ticket, no sideways scrolling", async ({
  page,
}) => {
  const errs = watchErrors(page);
  await login(page);
  await expect(
    page.getByRole("button", { name: "Kill switch" }).first(),
  ).toBeVisible();
  const overflow = async () =>
    page.evaluate(
      () =>
        document.documentElement.scrollWidth -
        document.documentElement.clientWidth,
    );
  expect(await overflow()).toBeLessThanOrEqual(1);
  await page.evaluate(() => localStorage.setItem("ta.trade.view", "advanced"));
  await nav(page, "Trade");
  await markPrice(page);
  // phones: one section at a time; the sticky Buy bar opens the ticket
  await expect(page.getByRole("tab", { name: "Chart" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await expect(
    page.getByRole("button", { name: /Review buy order/ }),
  ).toBeHidden();
  await page
    .locator(".ts-mbar")
    .getByRole("button", { name: "Sell / Short" })
    .click();
  await expect(page.getByRole("tab", { name: "Trade" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await expect(
    page.getByRole("button", { name: /Review sell order/ }),
  ).toBeVisible();
  expect(await overflow()).toBeLessThanOrEqual(1);
  // tables scroll inside their card, not the page
  await nav(page, "History");
  expect(await overflow()).toBeLessThanOrEqual(1);
  errs.check();
});

test("installable: manifest, icons, service worker scope", async ({
  page,
  request,
}) => {
  const m = await request.get("/app/manifest.webmanifest");
  expect(m.headers()["content-type"]).toContain("application/manifest+json");
  const manifest = await m.json();
  expect(manifest).toMatchObject({
    start_url: "/app/",
    scope: "/app/",
    display: "standalone",
  });
  for (const icon of manifest.icons as { src: string }[])
    expect((await request.get(icon.src)).ok()).toBeTruthy();
  expect((await request.get("/app/apple-touch-icon.png")).ok()).toBeTruthy();
  const sw = await request.get("/app/sw.js");
  expect(sw.headers()["service-worker-allowed"]).toBe("/app/");
  await page.goto("/app/");
  await expect(page.locator('link[rel="manifest"]')).toHaveAttribute(
    "href",
    "/app/manifest.webmanifest",
  );
  // Sent with cookies, so it still loads behind Cloudflare Access.
  await expect(page.locator('link[rel="manifest"]')).toHaveAttribute(
    "crossorigin",
    "use-credentials",
  );
});

test("quick trade: LONG sheet, hold to confirm, position card, close", async ({
  page,
}) => {
  const errs = watchErrors(page);
  await recordVibrations(page);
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
  // placing buzzed the phone (sounds & vibration, src/sounds.ts)
  await expect
    .poll(() =>
      page.evaluate(
        () => (window as unknown as { __vib: number[][] }).__vib.length,
      ),
    )
    .toBeGreaterThanOrEqual(1);
  // Positions: an SL -> TP bar once both protect the position (the fake exchange makes no
  // bracket legs, so here it asks for them; the bar itself: src/botCard.test.ts)
  await page.goto("/app/positions");
  await expect(page.getByTestId("range-BTCUSD")).toContainText(
    "needs SL and TP",
  );
  await page.goto("/app/trade");
  await page
    .locator(".qt-actions")
    .getByRole("button", { name: "Close", exact: true })
    .click();
  await expect(page.getByText(/No BTCUSD position/)).toBeVisible({
    timeout: 15_000,
  });
  // and so did the close
  await expect
    .poll(() =>
      page.evaluate(
        () => (window as unknown as { __vib: number[][] }).__vib.length,
      ),
    )
    .toBeGreaterThanOrEqual(1);
  // Advanced switches to the full screen and back (first clear any urgent pop-up from
  // other tests' alerts: it can sit over the button)
  const urgent = page.getByRole("alertdialog", { name: "Urgent" });
  if (await urgent.isVisible()) {
    await urgent
      .getByRole("button", { name: /^Dismiss/ })
      .last()
      .click();
  }
  await page.getByRole("button", { name: "Advanced" }).click();
  await expect(page.getByRole("tab", { name: "Chart" })).toBeVisible();
  await page.getByRole("button", { name: /Quick trade/ }).click();
  await expect(page.locator(".qt-bar")).toBeVisible();
  errs.check();
});

test("risk refusal shows the reason and the fix (quick sheet)", async ({
  page,
}) => {
  const errs = watchErrors(page);
  await login(page);
  const put = (data: Record<string, string>, n: string) =>
    page.request.put("/risk-limits?symbol=BTCUSD", {
      data,
      headers: {
        origin: new URL(page.url()).origin,
        "idempotency-key": `e2e-${Date.now()}-${n}`,
      },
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
  } finally {
    await expireAndRestore(page, put);
  }
  errs.check();
});

/** Raising a limit back needs step-up: answer it through the test hook first. */
async function expireAndRestore(
  page: import("@playwright/test").Page,
  put: (
    d: Record<string, string>,
    n: string,
  ) => Promise<import("@playwright/test").APIResponse>,
) {
  const code = (
    (await (await page.request.get("/__e2e__/totp")).json()) as { code: string }
  ).code;
  await page.request.post("/auth/step-up", {
    data: { code },
    headers: {
      origin: new URL(page.url()).origin,
      "idempotency-key": `e2e-${Date.now()}-s`,
    },
  });
  expect((await put({ max_order_size: "500" }, "b")).ok()).toBeTruthy();
}

test("bot page: what is running, and whether its engine reports", async ({ page }) => {
  const errs = watchErrors(page);
  await login(page);
  await nav(page, "Bot");
  // the e2e server has no strategies agent: said, not hidden
  await expect(page.getByTestId("running-now")).toContainText("OB bands (uses vj_bayes_ob)");
  await expect(page.getByTestId("running-now")).toContainText("not running");
  await expect(page.getByTestId("running-now")).not.toContainText("Pullback");
  await expect(page.getByRole("tab", { name: "Autopilot" })).toHaveCount(0);
  const overflow = await page.evaluate(
    () =>
      document.documentElement.scrollWidth -
      document.documentElement.clientWidth,
  );
  expect(overflow).toBeLessThanOrEqual(1);
  errs.check();
});

test("bot: paper risk (raising it needs the code) and the setup card settings", async ({
  page,
}) => {
  const errs = watchErrors(page);
  await login(page);
  await expireStepUp(page.request);
  await nav(page, "Bot");
  await page.getByRole("tab", { name: "Strategies" }).click();
  await expect(page.getByText("OB bands (uses vj_bayes_ob)")).toBeVisible();
  const risk = page.getByLabel("Risk per paper trade");
  const more = String(Number(await risk.inputValue()) + 1);
  await risk.fill(more);
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await answerStepUp(page);
  await expect(page.getByText("Risk per paper trade saved").first()).toBeVisible();
  // the setup cards for manual orders keep their settings: no code
  await page.getByRole("button", { name: "Show setup card settings" }).click();
  const zone = page.getByLabel("Pullback zone depth (x 5m ATR)");
  await zone.fill((await zone.inputValue()) === "0.8" ? "0.9" : "0.8"); // a real change
  await page.getByRole("button", { name: "Save settings" }).click();
  await expect(page.getByText("Setup card settings saved").first()).toBeVisible();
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
  const overflow = await page.evaluate(
    () =>
      document.documentElement.scrollWidth -
      document.documentElement.clientWidth,
  );
  expect(overflow).toBeLessThanOrEqual(1);
  errs.check();
});

test("dashboard bot card: today, open trade live, last results", async ({
  page,
}) => {
  const errs = watchErrors(page);
  await login(page);
  const card = page.locator(".card", { hasText: "Trading bots" });
  await expect(card.getByTestId("bot-tiles")).toContainText("Win rate");
  await expect(card.getByTestId("bot-tiles")).toContainText(/−\$228\.00/);
  const open = card.getByTestId("bot-open").first();
  await expect(open).toContainText("LONG 1000 BTCUSD");
  await expect(open).toContainText(/[+−]\$\d+\.\d\d \([+−]\d\.\d\dR\)/); // live $ and R
  await expect(open.locator(".bot-range-bar i")).toBeVisible();
  await expect(card.getByTestId("bot-waiting")).toContainText(
    /LIMIT\s*waiting for 2,990\.00 · cancels in \d+ min/,
  );
  await expect(card.locator(".bot-recent li")).toHaveCount(3);
  await expect(card.locator(".bot-recent")).toContainText("SHORT ETHUSD");
  errs.check();
});

test("amounts in rupees: rate in Settings, shown next to dollars", async ({
  page,
}) => {
  const errs = watchErrors(page);
  await login(page);
  await page.goto("/app/settings/account");
  const card = page.locator(".card", { hasText: "Amounts in rupees" });
  await card.getByLabel("USD to INR rate").fill("85");
  await expect(card).toContainText("Example: $100 ≈ ₹8,500");
  await card.getByRole("button", { name: "Save rate" }).click();
  await expect(
    page.getByText("Rupees shown at ₹85 per $1").first(),
  ).toBeVisible();
  await page.goto("/app/");
  const equity = page.locator(".stat", { hasText: "Equity (" });
  await expect(equity.locator(".inr")).toHaveText(/^≈ ₹[\d,]+$/);
  await expect(
    page.getByTestId("bot-tiles").locator(".inr").first(),
  ).toContainText("₹");
  // after a reload too (the rate comes from the server)
  await page.reload();
  await expect(equity.locator(".inr")).toBeVisible();
  // cleared: rupees hidden again
  await page.goto("/app/settings/account");
  await card.getByLabel("USD to INR rate").fill("");
  await card.getByRole("button", { name: "Save rate" }).click();
  await expect(page.getByText("Rupees hidden").first()).toBeVisible();
  await page.goto("/app/");
  await expect(page.locator(".stat", { hasText: "Equity (" })).toBeVisible();
  await expect(page.locator(".inr")).toHaveCount(0);
  errs.check();
});

test("risk: order size tiers, pick one, edit, apply (code for a bigger tier)", async ({
  page,
}) => {
  const errs = watchErrors(page);
  await login(page);
  const origin = new URL(page.url()).origin;
  const before = await (await page.request.get("/risk-limits")).json();
  await page.goto("/app/risk");
  const card = page.locator(".card", { hasText: "Order size tiers" });
  const picker = card.getByRole("radiogroup", { name: "Order size tier" });
  await expect(picker.getByRole("radio")).toHaveCount(10);
  // edit a tier that is not applied: stored only
  await picker.getByRole("radio", { name: "1,500" }).click();
  const loss = card.getByLabel("Max daily loss ($)");
  // a real change whatever an earlier run (other phone project) saved
  await loss.fill((await loss.inputValue()) === "123" ? "124" : "123");
  await card.getByRole("button", { name: "Save values" }).click();
  await expect(
    page.getByText("1,500-contract tier saved").first(),
  ).toBeVisible();
  await expect(card).toContainText("edited");
  // apply the 500 tier: it raises testnet's small limits (100x), so the code is asked
  await expireStepUp(page.request);
  // "500" or "500 applied" (the earlier phone project applied it); never "1,500"
  await picker.getByRole("radio", { name: /^500( applied)?$/ }).click();
  await card.getByRole("button", { name: "Apply 500 contracts" }).click();
  await answerStepUp(page);
  await expect(
    page.getByText("500-contract tier applied").first(),
  ).toBeVisible();
  await expect(
    card.getByRole("button", { name: "500 contracts applied" }),
  ).toBeDisabled();
  await expect(page.getByLabel("Max leverage").last()).toHaveValue("100");
  // put the original limits back for the other tests (lowering: no code needed)
  const keep = [
    "max_order_size",
    "max_order_notional",
    "max_position_notional",
    "max_total_exposure",
    "max_leverage",
    "max_daily_loss",
    "max_open_orders",
    "min_liq_distance_pct",
    "price_band_pct",
    "max_mark_age_s",
    "max_orders_per_minute",
    "correlation_groups",
  ];
  const r = await page.request.put("/risk-limits", {
    data: Object.fromEntries(keep.map((k) => [k, before[k]])),
    headers: { origin, "idempotency-key": `e2e-tier-${Date.now()}` },
  });
  expect(r.ok()).toBeTruthy();
  await page.reload();
  await expect(page.getByTestId("tier-drift")).toBeVisible(); // limits no longer the tier's
  errs.check();
});

test("trade chart: taller on phones, full screen and back", async ({
  page,
}) => {
  const errs = watchErrors(page);
  await login(page);
  await page.evaluate(() => localStorage.setItem("ta.trade.view", "advanced"));
  await page.goto("/app/trade/BTCUSD");
  await page.getByRole("tab", { name: "Chart" }).click();
  // an open long (whatever earlier tests did to the seeded one), for the PnL under the price
  await page.context().route("**/positions", (r) =>
    r.fulfill({
      contentType: "application/json",
      body: JSON.stringify([
        {
          symbol: "BTCUSD",
          product_id: 27,
          size: "10",
          entry_price: "49000",
          liquidation_price: "40000",
          margin: "5",
          unrealized_pnl: "1",
          realized_pnl: "0",
          mark_price: "49100",
          updated_at: new Date().toISOString(),
        },
      ]),
    }),
  );
  const vh = page.viewportSize()!.height;
  const chart = page.getByTestId("chart");
  await expect(chart).toBeVisible();
  expect((await chart.boundingBox())!.height).toBeGreaterThanOrEqual(
    Math.min(380, vh * 0.6),
  );
  // "Full screen" opens the chart in its own tab: the whole window, no app menu
  const link = page.getByRole("link", { name: "Full screen chart (new tab)" });
  await expect(link).toHaveAttribute("target", "_blank");
  const [tab] = await Promise.all([
    page.context().waitForEvent("page"),
    link.click(),
  ]);
  await tab.waitForLoadState();
  expect(tab.url()).toMatch(/\/app\/chart\/BTCUSD\?res=/);
  await expect(tab.locator(".chart-full")).toBeVisible();
  const full = (await tab.getByTestId("chart").boundingBox())!;
  expect(full.height).toBeGreaterThan(tab.viewportSize()!.height * 0.7);
  await expect(tab.getByRole("navigation")).toHaveCount(0);
  // the full screen shows the live price and has a way back to Trade (no clock on phones)
  await expect(tab.getByTestId("full-price")).toHaveText(/\d/);
  await expect(tab.getByTestId("clock")).toBeHidden();
  // the open position's live PnL sits under the price (no order card on a phone)
  await expect(tab.getByTestId("full-pos")).toHaveText(/^[+−-]?\$[\d.,]+$/);
  await expect(tab.getByTestId("full-pos")).toHaveClass(/pos|neg|muted/);
  await expect(tab.getByTestId("full-pos")).toHaveAttribute(
    "title",
    /^Open long 10 from 49000/,
  );
  // flat: today's realized PnL instead, KILL SWITCH still on screen
  await tab.context().unroute("**/positions");
  await tab
    .context()
    .route("**/positions", (r) =>
      r.fulfill({ contentType: "application/json", body: "[]" }),
    );
  await tab.context().route("**/pnl?period=day*", (r) =>
    r.fulfill({
      contentType: "application/json",
      body: JSON.stringify({ realized_pnl_gross: "12116.84" }),
    }),
  );
  await tab.reload();
  await expect(tab.getByTestId("full-pos")).toHaveText("today +$12,117");
  await expect(tab.getByTestId("full-pos")).toHaveClass(/pos/);
  const k2 = (await tab
    .getByRole("button", { name: /kill switch/i })
    .boundingBox())!;
  expect(k2.x + k2.width).toBeLessThanOrEqual(tab.viewportSize()!.width);
  // the timeframe is in the top line (controls hidden on a phone), with KILL SWITCH on screen
  const tf = tab.getByTestId("full-res");
  await tf.selectOption("1h");
  await expect(tf).toHaveValue("1h");
  expect(tab.url()).toMatch(/\?res=1h$/);
  const kill = (await tab
    .getByRole("button", { name: /kill switch/i })
    .boundingBox())!;
  expect(kill.x + kill.width).toBeLessThanOrEqual(tab.viewportSize()!.width);
  await tab.getByRole("link", { name: "Back to Trade" }).click();
  await expect(tab).toHaveURL(/\/app\/trade\/BTCUSD$/);
  await expect(tab.getByRole("navigation").first()).toBeVisible();
  await tab.close();
  errs.check();
});

/** Replace navigator.vibrate with a recorder (window.__vib). */
async function recordVibrations(page: Page): Promise<void> {
  await page.addInitScript(() => {
    const w = window as unknown as { __vib: number[][] };
    w.__vib = [];
    Object.defineProperty(navigator, "vibrate", {
      configurable: true,
      value: (p: number | number[]) => {
        w.__vib.push(Array.isArray(p) ? p : [p]);
        return true;
      },
    });
  });
}

test("sounds & vibration: settings per device, test buttons", async ({
  page,
}) => {
  const errs = watchErrors(page);
  await recordVibrations(page);
  await login(page);
  await page.goto("/app/settings/alerts");
  const card = page.locator(".card", { hasText: "Sounds & vibration" });
  await expect(card).toBeVisible();
  await card.getByRole("button", { name: "Order filled" }).click();
  expect(
    await page.evaluate(
      () => (window as unknown as { __vib: number[][] }).__vib,
    ),
  ).toEqual([[60, 40, 60]]);
  await card.getByLabel("Vibration").uncheck();
  await page.reload();
  await expect(card.getByLabel("Vibration")).not.toBeChecked();
  await card.getByRole("button", { name: "Kill switch" }).click();
  expect(
    await page.evaluate(
      () => (window as unknown as { __vib: number[][] }).__vib,
    ),
  ).toEqual([]);
  await card.getByLabel("Vibration").check();
  errs.check();
});

const PHONE_PAGES = [
  "",
  "trade",
  "positions",
  "orders",
  "history/orders",
  "history/fills",
  "history/trades",
  "history/funding",
  "journal",
  "news",
  "bot",
  "strategies",
  "risk",
  "audit",
  "server",
  "settings/account",
  "settings/devices",
  "settings/alerts",
  "settings/webhooks",
  "settings/deploy",
  "settings/ai",
];

test("every page fits the phone screen (wide tables become cards)", async ({
  page,
}) => {
  test.setTimeout(180_000);
  const errs = watchErrors(page);
  await login(page);
  // a stop-loss / take-profit row makes the widest table of the Risk page
  await page.goto("/app/risk");
  await page.getByLabel("Preset symbol").fill("ETHUSD");
  await page.getByLabel("SL points").fill("40");
  await page.getByLabel("TP points").fill("80");
  await page.getByRole("button", { name: /^(Add|Save)$/ }).click();
  const stepUp = page.getByRole("dialog", { name: "Confirm it's you" });
  if (await stepUp.isVisible({ timeout: 3000 }).catch(() => false))
    await answerStepUp(page);
  await expect(page.getByRole("button", { name: "Delete" })).toBeVisible();

  for (const path of PHONE_PAGES) {
    await page.goto("/app/" + path);
    await page.waitForTimeout(800);
    const wide = await page.evaluate(() => {
      const w = document.documentElement.clientWidth;
      const out: string[] = [];
      if (document.documentElement.scrollWidth > w + 1)
        out.push(`page ${document.documentElement.scrollWidth}px`);
      document.querySelectorAll("main *").forEach((e) => {
        const r = e.getBoundingClientRect();
        if (r.width > 0 && r.right > w + 1 && out.length < 3)
          out.push(`${e.tagName}.${String(e.className)}`);
      });
      return out;
    });
    expect(wide, `/${path} is wider than the screen`).toEqual([]);
  }
  // the deploy history uses the card layout and shows who, not an id
  await page.goto("/app/settings/deploy");
  await expect(page.getByText("Mattermost").first()).toBeVisible();
  await expect(page.getByText(/mattermost:/)).toHaveCount(0);

  await page.goto("/app/risk");
  await page.getByRole("button", { name: "Delete" }).click();
  if (await stepUp.isVisible({ timeout: 3000 }).catch(() => false))
    await answerStepUp(page);
  await expect(page.getByRole("button", { name: "Delete" })).toHaveCount(0);
  errs.check();
});

test("full-screen chart held sideways: controls hidden, chart fills it; FRVP on by default", async ({
  page,
}) => {
  const errs = watchErrors(page);
  await login(page);
  // a new device: nothing set (runs after the login helper's own init script)
  await page.addInitScript(() => localStorage.removeItem("ta.chart.livefrvp"));
  await page.setViewportSize({ width: 915, height: 412 });
  await page.goto("/app/chart/BTCUSD?res=7m");
  const chart = page.getByTestId("chart");
  await expect(chart).toBeVisible();
  await expect(page.getByLabel("Symbol")).toBeHidden();
  expect((await chart.boundingBox())!.height).toBeGreaterThan(412 * 0.9);
  // with the controls hidden there is still the price and a way back to Trade
  await expect(page.getByRole("link", { name: "Back to Trade" })).toBeVisible();
  await expect(page.getByTestId("full-price")).toBeVisible();
  await page.getByRole("button", { name: "Show chart controls" }).click();
  await expect(page.getByLabel("Symbol")).toBeVisible();
  // full screen has its own theme picker (no app menu there)
  await page.getByLabel("Theme").selectOption("light");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  await page.getByLabel("Theme").selectOption("black");
  // the live FRVP and the OB ideas are on without setting them up on this device
  await expect(page.getByTestId("draw-hint")).toContainText("1 drawing");
  await page.getByRole("button", { name: /Indicators/ }).click();
  await expect(page.getByLabel(/FRVP live/)).toBeChecked();
  await expect(page.getByLabel(/OB buy \/ sell ideas/)).toBeChecked();
  await page.keyboard.press("Escape");
  // the "Show:" chips switch layers at a tap and are remembered
  const chip = page.getByRole("button", { name: "Signals", exact: true });
  await expect(chip).toHaveAttribute("aria-pressed", "false"); // off by default (clutter)
  await chip.click();
  await expect(chip).toHaveAttribute("aria-pressed", "true");
  // switching a layer on explains it; every chip has the note on hover too
  await expect(page.getByText(/TP = take profit/)).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Zones", exact: true }),
  ).toHaveAttribute("title", /Down trend → supply rejects price → SELL/);
  // one note at a time: switching another layer on replaces it
  await page.getByRole("button", { name: "Table", exact: true }).click();
  await expect(page.getByText(/TP = take profit/)).toHaveCount(0);
  await expect(page.getByText(/moving-average table/)).toHaveCount(1);
  await expect(
    page.getByRole("button", { name: "Labels", exact: true }),
  ).toHaveAttribute("aria-pressed", "true");
  // the zones cheat sheet: every trend / zone / move, with what to do
  await page.getByRole("button", { name: "Zones guide" }).click();
  await expect(page.getByTestId("zone-guide")).toContainText("SELL ✅");
  // the smart money words, explained
  const smcGuide = page.getByTestId("smc-guide");
  await expect(smcGuide).toContainText("CHoCH");
  await expect(smcGuide).toContainText("Change of character");
  await expect(
    page.getByTestId("zone-guide").locator("table").first().locator("tbody tr"),
  ).toHaveCount(8);
  await expect(
    page.getByTestId("reversal-guide").locator("tbody tr"),
  ).toHaveCount(6);
  await page.reload();
  await page.getByRole("button", { name: "Show chart controls" }).click();
  await expect(
    page.getByRole("button", { name: "Signals", exact: true }),
  ).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("button", { name: "Fit candles to the screen" }).click();
  errs.check();
});

test("multi-chart on a phone: one chart with the rail, Short / Long docked at the bottom", async ({
  page,
}) => {
  const errs = watchErrors(page);
  await login(page);
  await page.goto("/app/multichart/full");
  const grid = page.getByTestId("multichart");
  await expect(grid.getByTestId("chart")).toHaveCount(1);
  await expect(page.getByRole("tab", { name: "2 × 2" })).toHaveCount(0);
  await expect(grid.getByTestId("chart-rail")).toBeVisible();
  await expect(
    page.getByRole("link", { name: "TradeArena home" }),
  ).toBeVisible();
  // the docked line: symbol, price, position; Short / Long open the order sheet
  const band = page.getByTestId("chart-order");
  await expect(
    band.getByRole("button", { name: "Show trading panel" }),
  ).toContainText("BTCUSD");
  const bandBox = (await band.boundingBox())!;
  const vp = page.viewportSize()!;
  expect(bandBox.y + bandBox.height).toBeGreaterThan(vp.height - 20); // docked at the bottom
  await band.getByRole("button", { name: "Long", exact: true }).tap();
  await expect(page.locator(".qt-hold")).toBeVisible();
  await page.getByRole("button", { name: "Cancel" }).tap();
  // the whole band opens as a sheet and collapses again
  await band.getByRole("button", { name: "Show trading panel" }).tap();
  await expect(band.getByTestId("co-day")).toBeVisible();
  // its sections fold to a line each: a tap opens one
  await expect(band.getByTestId("co-day")).not.toContainText("Closed today");
  await band.getByRole("button", { name: "Open Daily loss limit" }).tap();
  await expect(band.getByTestId("co-day")).toContainText("Closed today");
  await band.getByRole("button", { name: "Collapse trading panel" }).tap();
  await expect(
    band.getByRole("button", { name: "Show trading panel" }),
  ).toBeVisible();
  // no sideways scrolling
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(vp.width + 1);
  errs.check();
});

test("time machine odds on a phone: in the order sheet and the opened chart band", async ({
  page,
}) => {
  const errs = watchErrors(page);
  const sent = await fakeOdds(page);
  await login(page);
  await page.goto("/app/multichart/full");
  const band = page.getByTestId("chart-order");
  // the docked line's Short opens the sheet with the odds of that plan
  await band.getByRole("button", { name: "Short", exact: true }).tap();
  await expect(page.getByTestId("odds-line")).toContainText("target first 41%");
  expect(sent.one.at(-1)!.side).toBe("sell");
  await page.getByRole("button", { name: "Cancel" }).tap();
  // the opened band shows both sides, readable on a phone (no sideways scroll)
  await band.getByRole("button", { name: "Show trading panel" }).tap();
  const odds = band.getByTestId("co-odds");
  await expect(odds).toContainText("L 41%");
  await odds.getByRole("button", { name: "Show the odds" }).tap();
  await expect(odds).toContainText("Long target first 41%");
  await expect(odds).toContainText("Short target first 34%");
  const vp = page.viewportSize()!;
  const box = (await odds.boundingBox())!;
  expect(box.x + box.width).toBeLessThanOrEqual(vp.width + 1);
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(vp.width + 1);
  errs.check();
});

test("claude plan: connect from the phone (sign-in link, code, cancel)", async ({
  page,
}) => {
  const errs = watchErrors(page);
  await login(page);
  await page.goto("/app/settings/ai");
  await expect(page.getByTestId("plan-backend")).toContainText(
    "The AI runs on:",
  );
  await page.getByRole("button", { name: "Connect Claude plan" }).click();
  const stepUp = page.getByRole("dialog", { name: "Confirm it's you" });
  if (await stepUp.isVisible({ timeout: 3000 }).catch(() => false))
    await answerStepUp(page);
  // the real request waits for the server's deployer (not running here)
  await expect(page.getByTestId("plan-wait")).toContainText(
    "Waiting for the server",
  );
  await page.getByRole("button", { name: "Cancel" }).click();
  await expect(
    page.getByRole("button", { name: "Connect Claude plan" }),
  ).toBeVisible();
  // the deployer put the sign-in link in: open it, paste the code
  const link = "https://claude.ai/oauth/authorize?test123";
  let sent = "";
  await page.route("**/claude-plan", (r) =>
    r.fulfill({
      contentType: "application/json",
      body: JSON.stringify({
        backend: "API key",
        plan_on: false,
        api_key: true,
        connected_at: null,
        renew_by: null,
        deployer_alive: true,
        request: {
          id: 5,
          status: "link",
          url: link,
          message: "Open the link, sign in, paste the code",
          requested_at: new Date().toISOString(),
          finished_at: null,
        },
      }),
    }),
  );
  await page.route("**/claude-plan/5/code", (r) => {
    sent = JSON.parse(r.request().postData() ?? "{}").code;
    return r.fulfill({
      contentType: "application/json",
      body: '{"id":5,"status":"code"}',
    });
  });
  await page.reload();
  const open = page.getByRole("link", { name: "Open the Claude sign-in" });
  await expect(open).toHaveAttribute("href", link);
  await expect(open).toHaveAttribute("target", "_blank");
  const connect = page.getByRole("button", { name: "Connect", exact: true });
  await expect(connect).toBeDisabled();
  await page.getByLabel("Sign-in code").fill("  abc123#def456 ");
  await connect.click();
  await expect.poll(() => sent).toBe("abc123#def456");
  // connected another way (server.sh over SSH) after a failed try: no stale failure shown
  await page.unroute("**/claude-plan");
  await page.route("**/claude-plan", (r) =>
    r.fulfill({
      contentType: "application/json",
      body: JSON.stringify({
        backend: "Claude subscription (claude -p), API key as backup",
        plan_on: true,
        api_key: true,
        connected_at: new Date().toISOString(),
        renew_by: null,
        deployer_alive: true,
        request: {
          id: 6,
          status: "failed",
          url: null,
          message: "No token came back: try again",
          requested_at: new Date().toISOString(),
          finished_at: null,
        },
      }),
    }),
  );
  await page.reload();
  await expect(page.getByTestId("plan-backend")).toContainText(
    "Claude subscription",
  );
  await expect(page.getByTestId("plan-failed")).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: "Connect again" }),
  ).toBeVisible();
  errs.check();
});

test("phone: Claude plan usage on the Mindset row, KILL SWITCH alone on the top line", async ({
  page,
}) => {
  await page.route("**/jarvis/budget", (r) =>
    r.fulfill({
      contentType: "application/json",
      body: JSON.stringify({
        spent: 0,
        limit: 3,
        plan: {
          windows: [
            { name: "5h", used: 6, resets_at: null, status: "allowed" },
          ],
          top: { name: "5h", used: 6, resets_at: null, status: "allowed" },
          seen_at: 1,
          today: {
            calls: 4,
            input: 9000,
            output: 1000,
            cache_read: 0,
            api_usd: 0.2,
          },
        },
      }),
    }),
  );
  await login(page);
  const row = page.getByTestId("ai-spend-row");
  await expect(row).toHaveText("Claude 5h 6%");
  await expect(page.getByTestId("ai-spend-top")).toBeHidden();
  const kill = (await page
    .getByRole("button", { name: "Kill switch" })
    .first()
    .boundingBox())!;
  const pill = (await row.boundingBox())!;
  expect(kill.y + kill.height).toBeLessThan(pill.y); // the kill switch stays on the top line
  // hiding the tips keeps the usage
  await page.getByRole("button", { name: "Hide mindset tips" }).click();
  await expect(row).toHaveText("Claude 5h 6%");
  await row.click();
  await expect(page).toHaveURL(/\/app\/jarvis$/);
});

test("largest text: the kill switch stays whole and nothing scrolls sideways", async ({ page }) => {
  await login(page);
  await page.getByRole("button", { name: "More" }).click();
  await page.getByLabel("Text size (menu)").selectOption({ label: "Text: Largest" });
  const width = page.viewportSize()!.width;
  for (const path of ["/app/", "/app/bot", "/app/settings", "/app/chart/BTCUSD?res=7m"]) {
    await page.goto(path);
    const kill = page.getByRole("button", { name: /kill switch/i }).first();
    await expect(kill).toBeVisible();
    const b = (await kill.boundingBox())!;
    expect(b.x + b.width, path).toBeLessThanOrEqual(width);
    expect(await page.evaluate(() => document.documentElement.scrollWidth), path).toBeLessThanOrEqual(width);
  }
});

test("full-screen chart: exactly the screen, the top line and the times are never cut", async ({ page }) => {
  await login(page);
  // a wide phone font (Android lets the owner pick one) must not push KILL SWITCH off either
  for (const spacing of ["normal", "0.8px"]) {
    await page.goto("/app/chart/BTCUSD?res=7m");
    const { width, height } = page.viewportSize()!;
    const full = page.locator(".chart-full");
    await expect(full.locator(".chart canvas").first()).toBeVisible();
    await expect(page.getByTestId("full-price")).toHaveText(/\d/);
    await page.getByTestId("full-strip").evaluate((e, v) => {
      for (const x of e.querySelectorAll<HTMLElement>("*")) x.style.letterSpacing = v;
    }, spacing);
    // a swipe up moves nothing
    await full.evaluate((e) => e.scrollTo(0, 500));
    expect(await full.evaluate((e) => [e.scrollTop, e.scrollLeft])).toEqual([0, 0]);
    const chart = (await full.locator(".chart").boundingBox())!;
    expect(chart.y + chart.height).toBeLessThanOrEqual(height);
    expect(chart.y + chart.height).toBeGreaterThan(height - 12); // and it uses the room
    const strip = (await page.getByTestId("full-strip").boundingBox())!;
    for (const name of ["Show chart controls", "Back to Trade", "Kill switch"]) {
      const b = (await page.getByLabel(name).or(page.getByRole("button", { name })).first().boundingBox())!;
      expect(b.y, name).toBeGreaterThanOrEqual(strip.y);
      expect(b.x + b.width, name).toBeLessThanOrEqual(width - 2);
    }
  }
});

test("Explain / Ask pop out of one small button on every page and tuck away again", async ({ page }) => {
  await login(page);
  const show = page.getByRole("button", { name: "Show the Jarvis buttons" });
  const ask = page.getByRole("button", { name: /^Ask Jarvis( about this chart)?$/ });
  // on a full-screen chart it sits in the corner under the price scale: nothing covers the RSI
  await page.goto("/app/chart/BTCUSD?res=7m");
  await expect(show).toBeVisible();
  const explain = page.getByRole("button", { name: "What's happening on this chart" });
  await expect(explain).toHaveCount(0);
  const { height } = page.viewportSize()!;
  expect((await show.boundingBox())!.y).toBeGreaterThan(height - 34);
  await show.click();
  await expect(explain).toBeVisible();
  await expect(ask).toBeVisible();
  await page.touchscreen.tap(120, 300); // elsewhere: tucked away
  await expect(explain).toHaveCount(0);
  await show.click();
  await explain.click(); // picked: the window opens, the buttons go
  await expect(page.getByTestId("chart-story")).toBeVisible();
  await expect(ask).toHaveCount(0);
  // the other pages: the same button, clear of the tab bar and the Long / Short buttons
  for (const path of ["/app/", "/app/bot", "/app/trade/BTCUSD", "/app/multichart", "/app/multichart/full"]) {
    await page.goto(path);
    const btn = page.locator(".dock-btn"); // a menu on a full-screen chart, else straight to Ask
    await expect(btn, path).toBeVisible();
    const b = (await btn.boundingBox())!;
    expect(
      await page.evaluate(([x, y]) => !!document.elementFromPoint(x!, y!)?.closest(".dock"), [b.x + 23, b.y + b.height - 3]),
      path,
    ).toBe(true);
    for (const n of [/^Long/i, /^Short/i]) {
      const t = await page.getByRole("button", { name: n }).last().boundingBox({ timeout: 300 }).catch(() => null);
      if (t && t.y < height) expect(b.y + b.height <= t.y || b.y >= t.y + t.height || b.x >= t.x + t.width, `${path} ${n}`).toBe(true);
    }
  }
  // without a chart: a general question; "open positions page" is done at once
  await page.goto("/app/");
  await ask.click(); // no menu in between
  const chat = page.getByTestId("chart-chat");
  await chat.getByLabel("Your question to Jarvis").fill("open positions page");
  await chat.getByRole("button", { name: "Send" }).click();
  await expect(page).toHaveURL(/\/app\/positions$/);
  await expect(chat).toContainText("Opening positions");
  await chat.getByRole("button", { name: "Close the chat" }).click();
  // the Jarvis page is Jarvis: no button
  await page.goto("/app/jarvis");
  await expect(page.getByRole("button", { name: "Kill switch" }).first()).toBeVisible();
  await expect(page.locator(".dock-btn")).toHaveCount(0);
});

test("live P&L app: connect the phone, its key reads the feed at once, remove ends it", async ({
  page,
  baseURL,
}) => {
  test.skip(test.info().project.name !== "android", "the app is for Android");
  const errs = watchErrors(page);
  await login(page);
  await expireStepUp(page.request);
  await page.goto("/app/settings/alerts");
  const card = page.getByTestId("phone-app");
  const apk = await page.request.get("/app/tradearena-live.apk");
  expect(apk.headers()["content-type"]).toContain("android.package-archive");
  expect((await apk.body()).subarray(0, 2).toString()).toBe("PK");
  await card.getByRole("button", { name: "2. Connect this phone" }).click();
  await answerStepUp(page);
  const link = card.getByRole("link", { name: "3. Open it and connect" });
  const href = (await link.getAttribute("href"))!;
  expect(href).toContain("package=in.co.tradearena.live;end");
  await expect(card.getByText("never connected yet")).toBeVisible();

  // as the app does it: only the key, and the first line must come at once, not at the end
  const key = new URLSearchParams(href.split("?")[1]!.split("#")[0]).get("t")!;
  const stop = new AbortController();
  const r = await fetch(`${baseURL}/inbound/phone/pnl`, {
    headers: { authorization: `Bearer ${key}` },
    signal: stop.signal,
  });
  expect(r.status).toBe(200);
  const reader = r.body!.getReader();
  const first = JSON.parse(new TextDecoder().decode((await reader.read()).value)) as {
    rows: { n: string; p: number }[];
  };
  expect(Array.isArray(first.rows)).toBe(true);
  stop.abort();

  await card.getByRole("button", { name: "Remove" }).click();
  await expect(card.getByRole("button", { name: "Remove" })).toHaveCount(0);
  const gone = await fetch(`${baseURL}/inbound/phone/pnl`, {
    headers: { authorization: `Bearer ${key}` },
  });
  expect(gone.status).toBe(401);
  errs.check();
});
