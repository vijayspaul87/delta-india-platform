import { expect, test, type Page, type Route } from "@playwright/test";
import {
  answerStepUp,
  expireStepUp,
  fakeOdds,
  fakeSmc,
  login,
  markPrice,
  nav,
  totp,
  watchErrors,
} from "./helpers";

// One server, run in order: the tests build on each other's trading state.
test.describe.configure({ mode: "serial" });

async function fillTicket(
  page: Page,
  opts: { kind?: string; size: string; limit?: string },
) {
  if (opts.kind)
    await page.locator('select[name="kind"]').selectOption(opts.kind);
  await page.locator('input[name="size"]').fill(opts.size);
  if (opts.limit !== undefined)
    await page.locator('input[name="limit_price"]').fill(opts.limit);
}

// Jarvis on, as on the server (the test server has no AI key). A poll still in flight when
// the test ends finds the page gone: let it go quietly instead of failing the test.
async function jarvisOn(route: Route) {
  try {
    const r = await route.fetch();
    const j = await r.json();
    await route.fulfill({ response: r, json: { ...j, on: true } });
  } catch {
    await route.abort().catch(() => {});
  }
}

test("bot overview: a bot that is off says it is not tested or improved", async ({ page }) => {
  await login(page);
  await page.route("**/bot/journey", async (r) => {
    const b = await (await r.fetch()).json();
    for (const x of b.bots.slice(1)) x.phase = "off";
    await r.fulfill({ json: b });
  });
  await nav(page, "Bot");
  await expect(page.getByTestId("bj-off")).toContainText("Switched off: OB zones (7m, trailing), OB bands (vj_bayes_ob).");
  await expect(page.getByTestId("bj-ob_bands")).toContainText("Not tested while it is switched off");
});

test("bot overview: where each bot is in its loop, and what was done to its settings", async ({ page }) => {
  const errs = watchErrors(page);
  await login(page);
  await nav(page, "Bot");
  const all = page.getByTestId("bot-journey");
  await expect(all).toContainText(
    // another test may save a setting too, so only its count is open
    /1 nightly test, 1 paper setting changed by the app, \d+ changes? saved or approved by you \(1 live\)/,
  );
  // one bot has no settings form: it must not look as if it tunes itself
  await expect(page.getByTestId("bj-confluence_wide")).toContainText("Not in the nightly test");
  // paper and live settings differ: the new one is being proven
  const zones = page.getByTestId("bj-ob_zones_7m");
  await expect(zones).toContainText("Proving its paper setting: 4 of 10 trades");
  await expect(zones.getByRole("img")).toHaveAttribute("aria-label", /Proving its paper setting/);
  const bands = page.getByTestId("bj-ob_bands");
  await bands.getByRole("button", { name: /Show what was done/ }).click();
  const tuned = bands.getByTestId("bj-change").filter({ hasText: "trailing stop (ATR) 12 -> 10" });
  await expect(tuned).toContainText("by the app");
  await expect(tuned).toContainText("too early to say");
  errs.check();
});

test("login, dashboard, agents, strict CSP, service worker", async ({
  page,
}) => {
  const errs = watchErrors(page);
  await login(page);
  for (const a of ["risk", "execution", "reconciliation"])
    await expect(page.getByTestId(`agent-${a}`)).toContainText("running");
  await expect(page.getByTestId("agent-market_data")).toContainText(
    "not running",
  );
  await expect(page.getByTestId("deadman")).toContainText("Dead-man on");
  await expect(page.getByTestId("deadman-detail")).toContainText("Dead-man on");
  await expect(
    page.getByRole("button", { name: "KILL SWITCH" }).first(),
  ).toBeVisible();
  await expect(page.getByText("DEMO / TESTNET")).toBeVisible();
  await expect(page.getByText("E2E seeded alert")).toBeVisible();
  const resp = await page.request.get("/app/");
  expect(resp.headers()["content-security-policy"]).toContain(
    "script-src 'self'",
  );
  const sw = await page.evaluate(async () => {
    const reg = await navigator.serviceWorker.getRegistration("/app/");
    return reg?.scope ?? null;
  });
  expect(sw).toMatch(/\/app\/$/);
  errs.check();
});

test("trade ticket: preview, place a limit order, modify it, cancel it", async ({
  page,
}) => {
  const errs = watchErrors(page);
  await login(page);
  await nav(page, "Trade");
  // one trading screen: chart, order book, ticket, positions/orders tabs
  await expect(
    page.getByTestId("chart").locator("canvas").first(),
  ).toBeVisible();
  await expect(page.getByTestId("order-book")).toContainText("spread");
  await expect(page.getByRole("tab", { name: "Open orders" })).toBeVisible();
  await expect(page.getByTestId("market-strip")).toContainText("24h high");
  await expect(page.getByTestId("recent-trades")).toContainText("Time");
  // clicking a book level switches to a limit order at that price
  const level = page.getByTestId("order-book").locator("tr.book-bid").first();
  const levelPrice = (await level.locator("td").first().textContent())!.replace(
    /,/g,
    "",
  );
  await level.click();
  await expect(page.locator('select[name="kind"]')).toHaveValue("limit");
  expect(
    Number(await page.locator('input[name="limit_price"]').inputValue()),
  ).toBe(Number(levelPrice));
  await page.getByRole("tab", { name: "Fills" }).click();
  await expect(page.getByRole("heading", { name: "Fills" })).toBeVisible();
  await page.getByRole("tab", { name: "Positions" }).click();
  const mark = await markPrice(page);
  const limit = Math.round(mark * 0.99);
  await fillTicket(page, { kind: "limit", size: "2", limit: String(limit) });
  await expect(page.getByTestId("notional")).toContainText(
    (2 * 0.001 * limit).toFixed(2),
  );
  await expect(page.getByText("would pass")).toBeVisible();
  await expect(page.getByTestId("liq")).not.toHaveText("—");
  await page.getByRole("button", { name: "Review buy order" }).click();
  await expect(page.getByTestId("position-effect")).toContainText(
    /Opens long|You already hold|Reduces|Closes/,
  );
  await page.getByRole("button", { name: "Place buy order" }).click();
  await expect(page.getByTestId("order-status")).toContainText("done");
  await page.getByRole("button", { name: "Close" }).click();

  await nav(page, "Orders");
  const row = page.locator('tr[data-testid^="order-"]').first();
  await expect(row).toContainText("BTCUSD");
  await expect(row).toContainText(limit.toLocaleString("en-US"));
  await row.getByRole("button", { name: "Modify" }).click();
  const newLimit = limit - 50;
  await page
    .getByRole("dialog")
    .getByLabel("Limit price")
    .fill(String(newLimit));
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Modify" })
    .click();
  await expect(row).toContainText(newLimit.toLocaleString("en-US"), {
    timeout: 15_000,
  });
  await row.getByRole("button", { name: "Cancel" }).click();
  await expect(page.getByText("No open orders.")).toBeVisible({
    timeout: 15_000,
  });
  errs.check();
});

test("ticket works from leverage: size by margin %, costs, TP/SL by ROE, leverage presets", async ({
  page,
}) => {
  const errs = watchErrors(page);
  await login(page);
  await page.goto("/app/trade/BTCUSD");
  const mark = await markPrice(page);
  await page.locator('select[name="kind"]').selectOption("market");
  await expect(page.getByTestId("leverage")).toHaveText("10x");
  // 25% of the available margin, sized at 10x
  await page.getByRole("button", { name: "25%" }).click();
  await expect(page.getByTestId("size-note")).toContainText("contracts");
  const size = Number(await page.locator('input[name="margin"]').inputValue());
  expect(size).toBeGreaterThan(0);
  await expect(page.getByTestId("margin-req")).not.toHaveText("—");
  // back to contracts; liquidation estimate ~9.5% below for a 10x long
  await page.getByRole("radio", { name: "Contracts" }).click();
  await page.locator('input[name="size"]').fill("10");
  await expect(page.getByTestId("margin-req")).toContainText("USD");
  const req = Number(
    (await page.getByTestId("margin-req").textContent())!.replace(
      /[^0-9.]/g,
      "",
    ),
  );
  expect(Math.abs(req - (10 * 0.001 * mark) / 10)).toBeLessThan(1); // 10 contracts at 10x
  await expect(page.getByTestId("liq-est")).toContainText("% away");
  // TP at +20% ROE = +2% price move at 10x
  await page.getByLabel("Bracket (TP / SL)").check();
  await page.locator('input[name="tp_roe"]').fill("20");
  const tp = Number(await page.locator('input[name="tp"]').inputValue());
  expect(tp / mark).toBeGreaterThan(1.015);
  expect(tp / mark).toBeLessThan(1.025);
  await expect(page.getByTestId("tp-outcome")).toContainText("+");
  await page.locator('input[name="sl_roe"]').fill("10");
  await expect(page.getByTestId("sl-outcome")).toContainText("-");
  // leverage presets: above the Risk limit (10x) are disabled
  await page.getByRole("button", { name: "Change leverage" }).click();
  await expect(
    page.getByRole("button", { name: "5x", exact: true }),
  ).toBeEnabled();
  await expect(
    page.getByRole("button", { name: "20x", exact: true }),
  ).toBeDisabled();
  await page.getByRole("button", { name: "5x", exact: true }).click();
  await expect(page.getByTestId("lev-impact")).toContainText("20.00%");
  errs.check();
});

test("large order: two-step confirm, step-up prompt, retried with the same key", async ({
  page,
}) => {
  const errs = watchErrors(page);
  await login(page);
  await expireStepUp(page.request);
  await page.goto("/app/trade/BTCUSD");
  await markPrice(page);
  await fillTicket(page, { kind: "market", size: "60" }); // ~3000 USD > 2000 threshold
  await expect(page.getByText(/you will confirm twice/)).toBeVisible();
  await page.getByRole("button", { name: "Review buy order" }).click();
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByText(/Confirm again to send it/)).toBeVisible();
  await page.getByRole("button", { name: "Place buy order" }).click();
  await answerStepUp(page);
  await expect(page.getByTestId("order-status")).toContainText("done");
  // exactly one intent for this order: the retry reused the Idempotency-Key
  const intents = (await (
    await page.request.get("/intents?limit=50")
  ).json()) as {
    action: string;
    params: { size?: number };
  }[];
  expect(
    intents.filter((i) => i.action === "place" && i.params.size === 60),
  ).toHaveLength(1);
  errs.check();
});

test("positions update live and close 100%; history shows fills, round trip and CSV", async ({
  page,
}) => {
  const errs = watchErrors(page);
  await login(page);
  await nav(page, "Positions");
  const row = page.getByTestId("pos-BTCUSD");
  await expect(row).toContainText("+60", { timeout: 15_000 });
  await expect(page.getByTestId("side-BTCUSD")).toHaveText("LONG · buy");
  // the Trail box turns trailing on for an open position, and it stays on
  const trail = page.getByTestId("trail-BTCUSD");
  await expect(trail).not.toBeChecked();
  await trail.check();
  await expect(page.getByText("BTCUSD: stop-loss will trail")).toBeVisible();
  const part = page.getByTestId("partial-BTCUSD");
  await expect(part).not.toBeChecked();
  await part.check();
  await expect(page.getByText("BTCUSD: will take part profit")).toBeVisible();
  await page.reload();
  await expect(page.getByTestId("trail-BTCUSD")).toBeChecked({ timeout: 15_000 });
  await expect(page.getByTestId("partial-BTCUSD")).toBeChecked();
  await row.getByRole("button", { name: "100%" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Close" }).click();
  await expect(page.getByText("No open positions.")).toBeVisible({
    timeout: 20_000,
  });
  await expect(page.getByTestId("recently-closed")).toContainText("LONG", {
    timeout: 15_000,
  });

  await nav(page, "History");
  await page.getByRole("tab", { name: "Fills" }).click();
  await expect(page.locator("tbody tr")).toHaveCount(2, { timeout: 15_000 });
  await page.getByRole("tab", { name: "Closed positions" }).click();
  await expect(page.locator("tbody tr")).toHaveCount(1);
  await expect(page.locator("tbody tr").first()).toContainText("long");
  await page.getByRole("tab", { name: "Requests" }).click();
  await expect(page.locator("tbody")).toContainText("close_position");
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("link", { name: "Export fills CSV" }).click(),
  ]);
  const csv = await (await download.createReadStream()).toArray();
  const text = Buffer.concat(csv).toString();
  expect(text.split("\n")[0]).toContain("fee_est");
  expect(text.trim().split("\n")).toHaveLength(3);
  errs.check();
});

test("weekly review: the tuner's paper changes with evidence and an undo", async ({
  page,
}) => {
  const errs = watchErrors(page);
  await login(page);
  await page.goto("/app/review");
  const row = page.getByTestId("paper-change").first();
  await expect(row).toContainText("OB bands: trailing stop (ATR) 12 -> 10");
  await expect(row.getByRole("button", { name: "Undo" })).toBeVisible();
  await expect(page.getByTestId("live-suggestions")).toContainText("Nothing to decide");
  await expect(page.getByTestId("models")).toContainText("Analyst and trade reviews: Opus 5.5");
  // the exit scoreboard: every idea with each exit version, best first
  const sb = page.getByTestId("scoreboard-confluence_wide");
  await expect(sb).toContainText("24 ideas");
  await expect(sb.locator("tbody tr").first()).toContainText("trailing stop further behind (2x)");
  await expect(sb).toContainText("could be luck");
  await expect(sb.locator("tbody tr")).toHaveCount(4);
  await sb.getByRole("button", { name: /Show all 13/ }).click();
  await expect(sb.locator("tbody tr")).toHaveCount(13);
  await expect(page.getByTestId("scoreboard-conviction_4h")).toContainText("No ideas counted yet");
  // self-improvement: off until the owner turns it on; off again takes a watched change back
  const imp = page.getByTestId("self-improvement");
  await expect(imp).toContainText("uses its own exits");
  await page.getByRole("button", { name: "Turn on" }).click();
  await expect(imp).toContainText("nothing to test yet");
  await expect(imp.getByTestId("evolve-change").first()).toContainText("not clearly better");
  await page.getByRole("button", { name: "Turn off" }).click();
  await expect(imp).toContainText("uses its own exits");
  errs.check();
});

test("report card: your round trip with fills against the plan; losing-hours settings", async ({
  page,
}) => {
  const errs = watchErrors(page);
  await login(page);
  await page.goto("/app/history/report");
  await expect(page.getByTestId("report-card")).toBeVisible();
  await expect(page.getByTestId("shadow-account")).toContainText(/fixed rules|No trade/);
  await expect(page.getByTestId("rc-insights")).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId("rc-hours")).toBeVisible();
  await expect(page.getByTestId("rc-trades").locator("tbody tr").first()).toContainText("BTCUSD");
  await page.getByRole("tab", { name: "Challenge" }).click();
  await expect(page.getByTestId("challenge-leader")).toContainText("Too early to call");
  await expect(page.getByTestId("challenge-score")).toContainText("The app");
  await nav(page, "Risk");
  await expect(page.getByTestId("risk-partial")).toContainText("Part profit");
  const hours = page.getByTestId("risk-hours");
  await expect(hours.locator('select[name="bad_hours_mode"]')).toHaveValue("off");
  await expect(page.locator('select[name="edge_guard"]')).toHaveValue("alert");
  errs.check();
});

test("kill switch: no step-up to activate, orders rejected, release needs step-up", async ({
  page,
}) => {
  const errs = watchErrors(page);
  await login(page);
  await expireStepUp(page.request);
  await page.getByRole("button", { name: "KILL SWITCH" }).first().click();
  await page.getByRole("button", { name: "Yes, kill everything" }).click();
  await expect(
    page.getByRole("alert").filter({ hasText: "Kill switch is active" }),
  ).toBeVisible();
  await expect(
    page.getByRole("dialog", { name: "Confirm it's you" }),
  ).toBeHidden();

  await page.goto("/app/trade/BTCUSD");
  const mark = await markPrice(page);
  await fillTicket(page, {
    kind: "limit",
    size: "1",
    limit: String(Math.round(mark * 0.99)),
  });
  await expect(page.getByText("would be rejected")).toBeVisible();
  await page.getByRole("button", { name: "Review buy order" }).click();
  await page.getByRole("button", { name: "Place buy order" }).click();
  await expect(page.getByTestId("order-status")).toContainText("rejected");
  await expect(page.getByRole("dialog")).toContainText("kill_switch");
  await page.getByRole("button", { name: "Close" }).click();

  await page.getByRole("button", { name: /Kill switch is ON/ }).click();
  await page.getByRole("button", { name: "Release", exact: true }).click();
  await answerStepUp(page);
  await expect(
    page.getByRole("alert").filter({ hasText: "Kill switch is active" }),
  ).toBeHidden();
  errs.check();
});

test("chart renders candles with attribution and no CSP errors", async ({
  page,
}) => {
  const errs = watchErrors(page);
  await login(page);
  await nav(page, "Trade");
  await expect(
    page.getByTestId("chart").locator("canvas").first(),
  ).toBeVisible();
  await expect(
    page.getByRole("link", { name: "Charts by TradingView" }),
  ).toBeVisible();
  await page.getByLabel("Symbol").selectOption("ETHUSD");
  await expect(page).toHaveURL(/\/app\/trade\/ETHUSD$/);
  await expect(page.getByText(/No candles stored/)).toBeHidden();
  errs.check();
});

test("strategies: each card says how its settings did on older prices", async ({ page }) => {
  await login(page);
  await page.goto("/app/strategies");
  await expect(page.getByTestId("strategy-ob_bands").getByTestId("older-check")).toContainText("held on older prices");
  await expect(page.getByTestId("strategy-ob_zones_7m").getByTestId("older-check")).toContainText("lost on older prices");
});

test("strategies board lists the registered strategies", async ({ page }) => {
  const errs = watchErrors(page);
  await login(page);
  await nav(page, "Strategies");
  for (const name of ["ob_bands", "ob_zones_7m", "vj_bayes_ob"])
    await expect(page.getByTestId(`strategy-${name}`)).toBeVisible();
  await expect(page.getByTestId("strategy-vj_bayes_ob")).toContainText(
    "chart only",
  );
  await expect(
    page
      .getByTestId("strategy-vj_bayes_ob")
      .getByRole("button", { name: "Start" }),
  ).toHaveCount(0);
  // ob_bands starts in paper (migration 0031): pause it (never asks), then start it again
  // (asks for a code). This e2e server is testnet, where Paper sends orders: only one
  // strategy may trade a symbol, so pause the other one first.
  for (const other of ["ob_zones_7m"]) {
    const r = await page.request.put(`/strategies/${other}/state`, {
      data: { paused: true },
      headers: {
        origin: new URL(page.url()).origin,
        "idempotency-key": `e2e-${Date.now()}-${other}`,
      },
    });
    expect(r.ok()).toBeTruthy();
  }
  await expireStepUp(page.request);
  await page
    .getByTestId("strategy-ob_bands")
    .getByRole("button", { name: "Pause" })
    .click();
  await expect(page.getByTestId("strategy-ob_bands")).toContainText("stopped");
  await page
    .getByTestId("strategy-ob_bands")
    .getByRole("button", { name: "Start" })
    .click();
  await answerStepUp(page);
  await expect(page.getByTestId("strategy-ob_bands")).toContainText("trading");
  await expect(page.getByTestId("strategy-ob_bands")).toContainText(
    "flat (no position)",
  );

  // settings box for ob_bands: change two values, save, still there after a reload; the
  // tuned settings are folded away under "Advanced settings"
  const card = page.getByTestId("strategy-ob_bands");
  await card.getByRole("button", { name: "Settings" }).click();
  const form = page.getByTestId("strategy-form-ob_bands");
  await expect(form.getByLabel("Trend timeframe", { exact: true })).toHaveValue(
    "240",
  );
  await expect(form.getByLabel("Trend EMA slow")).toBeHidden();
  await form.getByText("Advanced settings").click();
  await expect(form.getByLabel("Trend EMA slow")).toBeVisible();
  // strategies trade BTCUSD only (TRADE_SYMBOLS): the symbol is already BTCUSD
  await expect(form.getByLabel("Symbol")).toHaveValue("BTCUSD");
  await form.getByLabel("Risk per trade (% of equity)").fill("0.25");
  await form.getByLabel("Limit order valid (bars)", { exact: true }).fill("4");
  await expireStepUp(page.request);
  await form.getByRole("button", { name: "Save 2 changes" }).click();
  await answerStepUp(page); // a paper (trading) strategy: changes ask for a code
  await expect(page.getByText("ob_bands (paper): 2 settings saved")).toBeVisible();
  // the live settings are another set: untouched, and the differences are listed
  await expect(page.getByTestId("paper-vs-live")).toContainText("Limit order valid (bars): paper 4, live");
  await page.getByRole("tab", { name: "Live settings" }).click();
  await expect(form.getByLabel("Limit order valid (bars)", { exact: true })).not.toHaveValue("4");
  await page.reload();
  await page
    .getByTestId("strategy-ob_bands")
    .getByRole("button", { name: "Settings" })
    .click();
  await expect(
    page.getByTestId("strategy-form-ob_bands").getByLabel("Symbol"),
  ).toHaveValue("BTCUSD");
  await expect(
    page
      .getByTestId("strategy-form-ob_bands")
      .getByLabel("Risk per trade (% of equity)"),
  ).toHaveValue("0.25");
  // the chart indicator's box opens here too
  await page
    .getByTestId("strategy-vj_bayes_ob")
    .getByRole("button", { name: "Settings" })
    .click();
  await expect(page.getByLabel("Posterior threshold")).toBeVisible();

  // backtests: the seed has only 4 h of candles, so the run explains what is missing
  await page.getByLabel("Backtest strategy").selectOption("ob_bands");
  await expect(page.getByLabel("Backtest symbol")).toHaveValue("BTCUSD"); // saved above
  await page.getByRole("button", { name: "Run backtest" }).click();
  await expect(
    page.getByText(/Backtest failed: only \d+ stored 1m mark candles/),
  ).toBeVisible({ timeout: 15000 });
  await expect(page.getByRole("cell", { name: "failed" })).toBeVisible();
  // Bybit history offers years; back on Delta's prices the period drops to a year
  await page.getByLabel("Backtest prices").selectOption("bybit");
  await page
    .getByLabel("Backtest period")
    .selectOption({ label: "last 3 years" });
  await page.getByLabel("Backtest prices").selectOption("mark");
  await expect(page.getByLabel("Backtest period")).toHaveValue("365");
  errs.check();
});

test("chart indicator: built timeframes, probability table, settings saved on the server", async ({
  page,
}) => {
  const errs = watchErrors(page);
  await login(page);
  await nav(page, "Trade");
  const res = page.getByLabel("Resolution");
  await expect(res).toHaveValue("7m"); // built from 1m candles
  const options = await res.locator("option").allTextContents();
  expect(options).toEqual([
    "1m",
    "5m",
    "7m",
    "10m",
    "15m",
    "30m",
    "1h",
    "2h",
    "4h",
    "1d",
  ]);
  await expect(page.getByTestId("indicator-table")).toContainText(
    /Big trend \(about \d+ (hours?|days?)\): /,
  );
  await expect(page.getByTestId("indicator-table")).toContainText("Short trend: ");
  await expect(page.getByTestId("trend-read")).toHaveText(/^BUY: ⚡ STRONG from 50,000, running /);
  await page.getByTestId("indicators-menu").click();
  for (const label of ["EMA 13", "EMA 20", "EMA 50", "EMA 150", "RSI 14"])
    await expect(page.getByLabel(label)).toBeChecked();
  await expect(page.getByTestId("indicator-warmup")).toBeVisible(); // the seed has only 4 h of 1m candles
  await res.selectOption("5m");
  await expect(page.getByTestId("indicator-table")).toBeVisible();

  await page.getByRole("button", { name: "Indicator settings" }).click();
  await page.getByLabel("Posterior threshold").fill("0.55");
  await expect(page.getByTestId("indicator-unsaved")).toBeVisible();
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByText("Indicator settings saved")).toBeVisible();
  await expect(page.getByTestId("indicator-unsaved")).toBeHidden();
  await page.reload();
  await page.getByRole("button", { name: "Indicator settings" }).click();
  await expect(page.getByLabel("Posterior threshold")).toHaveValue("0.55");
  // switching it off hides the table
  await page.getByTestId("indicators-menu").click();
  await page.getByLabel("Bayesian + OB").uncheck();
  await expect(page.getByTestId("indicator-table")).toBeHidden();
  errs.check();
});

test("risk limits: tightening is free, loosening asks for step-up", async ({
  page,
}) => {
  const errs = watchErrors(page);
  await login(page);
  await expireStepUp(page.request);
  await nav(page, "Risk");
  const size = page.locator('input[name="max_order_size"]');
  await expect(size).toHaveValue("500");
  await size.fill("400");
  await page.getByRole("button", { name: "Save 1 change" }).click();
  await expect(page.getByText(/Risk limits saved/)).toBeVisible();
  await expect(
    page.getByRole("dialog", { name: "Confirm it's you" }),
  ).toBeHidden();
  await size.fill("500");
  await page.getByRole("button", { name: "Save 1 change" }).click();
  await answerStepUp(page);
  await expect(size).toHaveValue("500");
  await nav(page, "Audit");
  await expect(page.locator("tbody")).toContainText("api.risk_limits");
  errs.check();
});

test("passkeys: add with step-up, sign in with it, devices and alerts settings", async ({
  page,
}) => {
  const errs = watchErrors(page);
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("WebAuthn.enable");
  await cdp.send("WebAuthn.addVirtualAuthenticator", {
    options: {
      protocol: "ctap2",
      transport: "internal",
      hasResidentKey: true,
      hasUserVerification: true,
      isUserVerified: true,
      automaticPresenceSimulation: true,
    },
  });
  await login(page);
  await expireStepUp(page.request);
  await page.goto("/app/settings/account");
  await page.getByLabel("Passkey name").fill("e2e key");
  await page
    .getByRole("button", { name: "Add a passkey on this device" })
    .click();
  await answerStepUp(page);
  await expect(page.getByText("e2e key")).toBeVisible();

  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(
    page.getByRole("button", { name: "Sign in with passkey" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Sign in with passkey" }).click();
  await expect(page.getByRole("link", { name: "TradeArena" })).toBeVisible();

  // step-up with the passkey instead of a code
  await expireStepUp(page.request);
  await page.goto("/app/strategies");
  await page.goto("/app/settings/account");
  await page.getByRole("button", { name: "Remove" }).click();
  await page
    .getByRole("dialog", { name: "Remove passkey?" })
    .getByRole("button", { name: "Remove" })
    .click();
  const stepup = page.getByRole("dialog", { name: "Confirm it's you" });
  await stepup.getByRole("button", { name: "Use passkey" }).click();
  await expect(page.getByText("No passkeys yet.")).toBeVisible();

  await page.getByRole("tab", { name: "Devices & sessions" }).click();
  await expect(page.getByText("this device")).toBeVisible();
  await expect(page.getByText("this session")).toBeVisible();
  await page.getByRole("tab", { name: "Alerts" }).click();
  await expect(page.getByTestId("push-state")).toHaveText("off");
  await expect(page.getByText("E2E seeded alert")).toBeVisible();
  // only STRONG and PROBABLE ideas reach the phone, until the owner turns it off
  const strong = page.locator(".card", { hasText: "Only STRONG and PROBABLE alerts" });
  await expect(strong.getByTestId("strong-only")).toContainText("Weaker ideas stay in the app");
  await strong.getByRole("button", { name: "Turn off" }).click();
  await expect(strong.getByTestId("strong-only")).toContainText("Every trade idea goes to Mattermost");
  await strong.getByRole("button", { name: "Turn on" }).click();
  await expect(strong.getByTestId("strong-only")).toContainText("Weaker ideas stay in the app");
  await page.getByRole("button", { name: "Send test alert" }).click();
  await expect(page.getByText(/Test important alert queued/)).toBeVisible();
  errs.check();
});

test("revoking another device signs it out", async ({ browser }) => {
  const a = await browser.newContext();
  const b = await browser.newContext();
  const pa = await a.newPage();
  const pb = await b.newPage();
  await login(pa);
  await login(pb);
  await pa.goto("/app/settings/devices");
  await expect(pa.getByText("this device")).toBeVisible();
  const other = pa
    .locator('tr[data-testid^="device-"]')
    .filter({ hasNotText: "this device" })
    .filter({ hasNotText: "revoked" });
  const n = await other.count();
  expect(n).toBeGreaterThan(0);
  // revoke every other device (earlier tests' contexts included), then b is signed out
  for (let i = 0; i < n; i++) {
    await other.first().getByRole("button", { name: "Revoke" }).click();
    await expect(other).toHaveCount(n - i - 1);
  }
  await pb.goto("/app/positions");
  await expect(
    pb.getByRole("button", { name: "Sign in with code" }),
  ).toBeVisible();
  await a.close();
  await b.close();
});

test("idle lock: hides the app and unlocks with a code", async ({ page }) => {
  await page.clock.install();
  await login(page);
  await page.clock.fastForward("58:00"); // an hour without a click, not less
  await expect(page.getByRole("link", { name: "TradeArena" })).toBeVisible();
  await page.clock.fastForward("03:00");
  await expect(page.getByRole("heading", { name: "Locked" })).toBeVisible();
  await expect(page.getByRole("link", { name: "TradeArena" })).toBeHidden();
  await page.getByLabel(/authenticator code/i).fill(await totp(page.request));
  await page.getByRole("button", { name: "Unlock with code" }).click();
  await expect(page.getByRole("link", { name: "TradeArena" })).toBeVisible();
});

test("TradingView webhook: create with step-up, alerts trade through risk, log shows them", async ({
  page,
  request,
}) => {
  const errs = watchErrors(page);
  await login(page);
  await expireStepUp(page.request);
  await page.goto("/app/settings/webhooks");
  await expect(page.getByTestId("webhook-local-warning")).toBeVisible();
  await page.getByLabel("Webhook name").fill("tv-e2e");
  await page.getByLabel("BTCUSD").check();
  await page.getByLabel("Max size per order").fill("3");
  await page.getByLabel("Max position").fill("3");
  await page.getByRole("button", { name: "Create webhook" }).click();
  await answerStepUp(page);
  const url = await page.getByTestId("webhook-url").inputValue();
  const example = JSON.parse(
    (await page.getByTestId("webhook-message").textContent()) ?? "{}",
  ) as Record<string, unknown>;
  expect(url).toMatch(/\/inbound\/tradingview\/[\w-]+$/);
  expect(example.action).toBe("{{strategy.order.action}}");
  await page.getByRole("button", { name: "Done" }).click();

  // What TradingView would send once the placeholders are filled in: a separate client with
  // no cookies, no Origin and no Idempotency-Key.
  const send = (msg: Record<string, unknown>) =>
    request.post(url, { data: { ...example, ...msg } });
  const buy = await send({ action: "buy", size: 2, id: "e2e-1" });
  expect(buy.status()).toBe(202);
  expect(
    await (await send({ action: "buy", size: 2, id: "e2e-1" })).json(),
  ).toMatchObject({ replayed: true });
  const tooBig = await send({ action: "buy", size: 4, id: "e2e-2" });
  expect(tooBig.status()).toBe(422);
  expect((await tooBig.json()).error).toBe("size_above_max");

  await nav(page, "Positions");
  await expect(page.getByTestId("pos-BTCUSD")).toContainText("webhook:tv-e2e");
  expect((await send({ action: "close", id: "e2e-3" })).status()).toBe(202);
  await expect(page.getByText("No open positions.")).toBeVisible();

  await page.goto("/app/settings/webhooks");
  await page
    .getByTestId("webhook-tv-e2e")
    .getByRole("button", { name: "Log" })
    .click();
  const log = page.getByTestId("deliveries-tv-e2e");
  await expect(log).toContainText("close BTCUSD");
  await expect(log).toContainText("size_above_max");
  await expect(log).toContainText("done");
  // turning it off needs no code; alerts are then refused
  await expireStepUp(page.request);
  await page
    .getByTestId("webhook-tv-e2e")
    .getByRole("button", { name: "Turn off" })
    .click();
  // wait for Turn on (the server has it off): "off" alone also matches the Turn off button
  await expect(
    page.getByTestId("webhook-tv-e2e").getByRole("button", { name: "Turn on" }),
  ).toBeVisible();
  expect((await send({ action: "buy", size: 1, id: "e2e-4" })).status()).toBe(
    403,
  );
  errs.check();
});

test("journal explains the webhook trade and saves a note", async ({
  page,
}) => {
  const errs = watchErrors(page);
  await login(page);
  await nav(page, "Journal");
  await expect(page.getByTestId("journal-stats")).toContainText(
    "Closed trades",
  );
  // the webhook test above bought 2 BTCUSD from TradingView and closed it from TradingView
  const card = page
    .locator("section.trade-card")
    .filter({ hasText: "TradingView → TradingView" })
    .first();
  await expect(card).toBeVisible();
  if (
    (await card.locator(".trade-head").getAttribute("aria-expanded")) !== "true"
  )
    await card.locator(".trade-head").click();
  await expect(card.getByTestId("trade-story")).toContainText(
    "TradingView alert “tv-e2e”",
  );
  await card.getByLabel("Trade note").fill("e2e note");
  await card.getByRole("button", { name: "fomo" }).click();
  await card.getByRole("radio", { name: "4 stars" }).click();
  await card.getByRole("button", { name: "Save note" }).click();
  await expect(page.getByText("Journal note saved")).toBeVisible();
  await page.reload();
  const again = page
    .locator("section.trade-card")
    .filter({ hasText: "TradingView → TradingView" })
    .first();
  await expect(again).toBeVisible();
  if (
    (await again.locator(".trade-head").getAttribute("aria-expanded")) !==
    "true"
  )
    await again.locator(".trade-head").click();
  await expect(again.getByLabel("Trade note")).toHaveValue("e2e note");
  errs.check();
});

test("journal: AI analysis of a trade at entry and exit, questions, and what to improve", async ({ page }) => {
  const errs = watchErrors(page);
  await login(page);
  await nav(page, "Journal");
  await page.getByRole("tab", { name: "Paper trades" }).click();
  const row = page.locator("tr.pj-row").filter({ hasText: "autopilot" }).filter({ hasText: "XAUTUSD" }).first();
  await row.click();
  const ta = page.getByTestId("trade-analysis").first();
  await expect(ta.getByTestId("ta-open")).toContainText("Grade B");
  await expect(ta.getByTestId("ta-open")).toContainText("Improve: Give gold stops 1.2 ATR.");
  await expect(ta.getByTestId("ta-close")).toContainText("Worked as planned");
  await expect(ta.getByTestId("ta-close")).toContainText("let winner run");
  await expect(ta.getByTestId("ta-question")).toContainText("Why not hold for 2.5R?");
  await expect(ta.getByRole("button", { name: "Re-analyse" })).toBeVisible();
  // Analysis tab: the digest, the tally, /ask answers and the newest reviews
  await page.getByRole("tab", { name: "Analysis" }).click();
  await expect(page.getByTestId("digest")).toContainText("Skip reversal setups until 30 trades prove them");
  await expect(page.getByTestId("digest")).toContainText("Keep: Trailing winners from +1.5R.");
  await expect(page.getByTestId("tally")).toContainText("1 trade reviewed");
  await expect(page.getByTestId("analysis-feed")).toContainText("Q: market read?");
  await expect(page.getByTestId("analysis-feed")).toContainText("Improve: Give gold stops 1.2 ATR.");
  await expect(page.getByTestId("analysis-tab")).toContainText("The AI analyst is off");
  errs.check();
});

test("journal: market journal check-ins every 10 minutes, graded, with the scorecard", async ({ page }) => {
  const errs = watchErrors(page);
  await login(page);
  await nav(page, "Journal");
  await page.getByRole("tab", { name: "Market" }).click();
  const mj = page.getByTestId("market-journal");
  await expect(mj).toContainText("Every 10 minutes the analyst answers the same questions");
  const btc = page.getByTestId("mj-score-BTCUSD");
  await expect(btc).toContainText("25% hit rate · 4 calls (1 hit, 3 missed, 0 ran out of time)");
  await expect(btc).toContainText("Weak spot: against the 4h trend calls hit 0% of 3");
  await expect(page.getByTestId("mj-score-XAUTUSD")).toContainText("no graded calls yet");
  await expect(btc.getByRole("button", { name: "Ask now" })).toBeDisabled(); // no key in e2e
  const items = page.getByTestId("mj-item");
  await expect(items).toHaveCount(5);
  await expect(items.first()).toContainText(/CHECKING TILL \d\d:\d\d/);
  await expect(items.nth(1)).toContainText("HIT");
  await expect(items.nth(1)).toContainText("target 50300 reached at 08:12 UTC");
  await expect(items.nth(2)).toContainText("MISSED");
  await items.first().getByText(/questions and answers/).click();
  await expect(items.first()).toContainText("What could go wrong, and what would change your mind?");
  await expect(items.first()).toContainText("Calls against the 4h trend keep missing");
  await page.getByRole("group", { name: "Market journal symbol" }).getByRole("button", { name: "Gold" }).click();
  await expect(page.getByText("No check-ins yet")).toBeVisible();
  errs.check();
});

test("jarvis: a heads-up about your own position shows on any screen", async ({ page }) => {
  // the card reads out what Jarvis said since the last visit (at most 15 minutes back)
  await page.addInitScript(() => localStorage.setItem("jv-heard", new Date(Date.now() - 14 * 60_000).toISOString()));
  await login(page);
  await nav(page, "Positions");
  const card = page.getByTestId("jv-headsup");
  await expect(card).toContainText("Your position: Position opened: BTCUSD long 10");
  await expect(card).toContainText("Put one under 49,400.");
  await card.getByRole("link", { name: "Open Jarvis" }).click();
  await expect(page).toHaveURL(/\/jarvis$/);
  await expect(card).toHaveCount(0);
});

test("jarvis: the core, panels, thoughts with answers and the live behind-the-scenes feed", async ({ page }) => {
  const errs = watchErrors(page);
  await login(page);
  await nav(page, "Jarvis");
  const j = page.getByTestId("jarvis");
  await expect(page.getByTestId("jv-state")).toContainText("ANTHROPIC_API_KEY"); // no key in e2e
  await expect(page.getByTestId("jv-core")).toHaveAttribute("data-mood", "off");
  await expect(page.getByTestId("jv-core")).toContainText("offline");
  await page.getByTestId("jv-mic").click(); // no key: it says why instead of listening
  await expect(page.getByText(/Jarvis is off|cannot listen/)).toBeVisible();
  await expect(page.getByTestId("jv-core")).toHaveAttribute("data-mood", "off");
  await expect(j).toContainText("today: 3 thoughts · 3 actions");
  await expect(j).toContainText("Sonnet 5.5 for routine · Sonnet 5.5 for your questions · Opus 5.5 for live money and plans");
  await expect(page.getByTestId("jv-market")).toContainText("Bitcoin");
  await expect(page.getByTestId("jv-tools")).toContainText("pause_strategy");
  await expect(page.getByTestId("jv-wakes")).toContainText("second opinion");
  // thoughts keep their full height in the scrolling list (a squashed row overlapped the next)
  const squashed = await page
    .getByTestId("jv-tasks")
    .locator(".jv-task")
    .evaluateAll((els) => els.filter((e) => e.scrollHeight > e.clientHeight + 1).length);
  expect(squashed).toBe(0);
  await page.getByTestId("jv-tab-activity").click();
  const neural = page.getByTestId("jv-neural");
  await expect(neural.locator("svg")).toBeVisible();
  await expect(neural).toContainText("Chart watch");
  await expect(neural).toContainText("pause_strategy");
  await expect(page.getByTestId("jv-neural-trace").locator("li").first()).not.toBeEmpty();
  await page.getByTestId("jv-tab-books").click();
  const bk = page.getByTestId("jv-book");
  await expect(page.getByTestId("jv-book-line")).toHaveText("2 trades · +0.96R · 50% won · PF 1.92");
  await expect(bk).toContainText("2 closed trades (need 50)");
  await expect(bk).toContainText("AGREE right 1 of 1, DISAGREE right 1 of 1 (100% right)");
  await expect(bk).toContainText("trend pullback");
  await expect(bk).toContainText("open");
  await expect(page.getByTestId("jv-book-mode")).toHaveText("PAPER");
  await expect(page.getByTestId("jv-book-live")).toHaveCount(0); // never went live
  await expect(bk.getByRole("button", { name: "Live (real orders)" })).toBeDisabled(); // not ready
  await expect(page.getByTestId("jv-watching")).toContainText("Jarvis watches");
  await page.getByTestId("jv-tab-lab").click();
  const labPanel = page.getByTestId("jv-lab");
  await expect(labPanel).toContainText("#1 · 2 years of Bybit history · BTCUSD, XAUTUSD");
  await expect(labPanel.getByTestId("jv-lab-pause")).toContainText("losing in both halves");
  await expect(labPanel.getByTestId("jv-lab-row")).toHaveCount(4);
  await expect(labPanel.getByTestId("jv-lab-row").first()).toContainText("OB zones (7m, trailing)");
  await expect(labPanel.getByTestId("jv-lab-row").first()).toContainText("promising");
  await expect(page.getByTestId("jv-lab-run")).toHaveText("Backtest everything");
  await page.getByTestId("jv-tab-code").click();
  const code = page.getByTestId("jv-code");
  await expect(code.getByTestId("jv-code-setup")).toBeVisible(); // no GitHub token in tests
  await expect(code.getByTestId("jv-code-row")).toHaveCount(2);
  await expect(code.getByTestId("jv-code-stage").first()).toHaveText("waiting for you");
  await expect(code.getByTestId("jv-code-send")).toBeVisible();
  await expect(code.getByTestId("jv-code-merge")).toBeDisabled(); // until DEPLOY is typed
  await code.getByLabel("Type DEPLOY").fill("DEPLOY");
  await expect(code.getByTestId("jv-code-merge")).toBeEnabled();
  await expect(code).toContainText("Chart.tsx");
  await page.getByTestId("jv-tab-live").click();
  await expect(page.getByTestId("jv-memory")).toContainText("1 rules · 1 patterns · 1 mistakes · 1 notes");
  await expect(page.getByTestId("jv-mem-check").first()).toContainText("19 of 22 trades agreed (a proven rule)");
  await expect(page.getByTestId("jv-schedule")).toContainText("Morning plan 08:30 IST · evening report 23:30 IST");
  await expect(page.getByTestId("jv-memory")).toContainText("tested twice before keep failing");
  await page.getByTestId("jv-tab-activity").click();
  const feed = page.getByTestId("jv-feed");
  await expect(feed).toContainText("Losing streak: OB bands BTCUSD 4 losses in a row");
  await expect(feed).toContainText("pause_strategy");
  await expect(feed).toContainText("Cooling down (trade_lost)");
  await feed.getByRole("button", { name: "Actions only" }).click();
  await expect(feed).not.toContainText("Cooling down");
  await feed.getByText(/pause_strategy\(/).click();
  await expect(feed).toContainText("Paused ob_bands (no new trades).");
  await feed.getByRole("button", { name: /Open thought #/ }).click();
  const picked = page.getByTestId("jv-picked");
  await expect(picked.locator("strong").first()).toHaveText("What happened:");
  await expect(picked).toContainText("paused OB bands");
  await page.getByTestId("jv-tab-live").click();
  const tasks = page.getByTestId("jv-tasks");
  await expect(tasks).toContainText("thinking");
  await expect(tasks).toContainText("You asked: How is gold doing today?");
  await expect(page.getByRole("button", { name: "Write it up now" })).toBeVisible();
  await expect(page.getByTestId("jv-tab-badge-needs")).toHaveText("1"); // the pending proposal
  await page.getByTestId("jv-tab-needs").click();
  const needs = page.getByTestId("jv-needs");
  await expect(needs).toContainText("Needs you (1)");
  await expect(page.getByTestId("jv-proposal")).toContainText("Looser guard: warn in your losing hours");
  await expect(page.getByTestId("jv-proposal")).toContainText("Approve (asks for your code)");
  await expect(needs).toContainText("bad hours warn -> block");
  await expect(page.getByTestId("jv-ideas")).toContainText("Skip pullbacks at a level tested twice");
  // undo a change from the feed: it is struck through
  await page.getByTestId("jv-tab-activity").click();
  await feed.getByTestId("jv-feed-undo").click();
  await page.getByTestId("jv-tab-needs").click();
  await expect(needs.locator(".jv-undone", { hasText: "smart money alerts say WAIT" })).toBeVisible();
  await expect(feed.getByTestId("jv-feed-undo")).toHaveCount(0);
  await page.getByTestId("jv-proposal").getByRole("button", { name: "Reject" }).click();
  await expect(needs).toContainText("rejected by e2e");
  await expect(page.getByTestId("jv-tab-badge-needs")).toHaveCount(0); // nothing waits now
  // build next: "I built it" takes it off the list; it can be brought back
  await page.getByTestId("jv-idea").getByRole("button", { name: "I built it" }).click();
  await expect(page.getByTestId("jv-idea")).toHaveCount(0);
  await page.getByTestId("jv-ideas-hidden").click();
  const hidden = page.getByTestId("jv-idea-hidden");
  await expect(hidden).toContainText("Skip pullbacks at a level tested twice · marked done");
  await hidden.getByRole("button", { name: "Bring back" }).click();
  await expect(page.getByTestId("jv-idea")).toHaveCount(1);
  // ticked ideas go to Claude as ONE drafted change, in the Code tab; dropping it brings them back
  await expect(page.getByTestId("jv-ideas-send")).toHaveText("Send all to Claude as one change");
  await page.getByTestId("jv-ideas-send").click();
  await expect(page.getByTestId("jv-tab-code")).toHaveAttribute("aria-selected", "true");
  const drafted = page.getByTestId("jv-code-row").filter({ hasText: "Skip pullbacks at a level tested twice" });
  await expect(drafted).toBeVisible();
  await drafted.getByTestId("jv-code-drop").click();
  await expect(drafted).toContainText(/rejected/i);
  await page.getByTestId("jv-tab-needs").click();
  await expect(page.getByTestId("jv-idea")).toHaveCount(1);
  await page.getByTestId("jv-idea").getByRole("button", { name: "I built it" }).click();
  await expect(page.getByTestId("jv-idea")).toHaveCount(0);
  await page.getByTestId("jv-ask").fill("Why did BTC lose today?");
  await expect(page.getByRole("button", { name: "Ask", exact: true })).toBeDisabled(); // off without a key
  await page.getByTestId("jv-ask").press("Enter"); // Enter sends (no new line); off here, so nothing goes
  await expect(page.getByTestId("jv-ask")).toHaveValue("Why did BTC lose today?");
  await page.getByTestId("jv-ask").press("Shift+Enter"); // Shift+Enter is a new line
  await expect(page.getByTestId("jv-ask")).toHaveValue("Why did BTC lose today?\n");
  // a near miss asks first: "Did you mean …?" (Jarvis is off here, so no "Ask Jarvis instead")
  await page.getByTestId("jv-ask").fill("is the gold 5 chart there");
  await page.getByTestId("jv-ask").press("Enter");
  await expect(page.getByTestId("jv-guess")).toContainText("open the gold 5m chart");
  await expect(page.getByTestId("jv-guess-ask")).toHaveCount(0);
  await page.getByTestId("jv-guess-yes").click();
  await expect(page).toHaveURL(/\/app\/trade\/XAUTUSD\?res=5m$/);
  await page.goto("/app/jarvis");
  await expect(page.getByTestId("jv-screen-misses")).toContainText("is the gold 5 chart there");
  // the free brain: what went free this week; training is code only, so it runs with the AI off
  await page.getByTestId("jv-tab-live").click();
  const brainPanel = page.getByTestId("jv-free-brain");
  await expect(brainPanel).toContainText(/questions|No questions/);
  await brainPanel.getByRole("button", { name: "Train now" }).click();
  await expect(brainPanel).toContainText("Last trained");
  // screen commands need no AI (work while Jarvis is off): open the chart the way it was asked
  await page.getByTestId("jv-ask").fill("open btc 15 minute chart with trendlines");
  await page.getByTestId("jv-ask").press("Enter");
  await expect(page).toHaveURL(/\/app\/trade\/BTCUSD\?res=15m$/);
  expect(await page.evaluate(() => localStorage.getItem("ta.chart.trendlines"))).toBe("1");
  await expect(page.getByLabel("Resolution").first()).toHaveValue("15m");
  // the same in Kannada and Hindi (as the browser writes them), answered in that language
  await page.goto("/app/jarvis");
  await page.getByTestId("jv-lang").selectOption("kn");
  await page.getByTestId("jv-ask").fill("ಚಿನ್ನದ ಐದು ನಿಮಿಷದ ಚಾರ್ಟ್ ತೆರೆ");
  await page.getByTestId("jv-ask").press("Enter");
  await expect(page).toHaveURL(/\/app\/trade\/XAUTUSD\?res=5m$/);
  await expect(page.getByText("ಚಿನ್ನದ 5m ಚಾರ್ಟ್ ತೆರೆಯುತ್ತಿದ್ದೇನೆ")).toBeVisible();
  await page.goto("/app/jarvis");
  await page.getByTestId("jv-lang").selectOption("hi");
  await page.getByTestId("jv-ask").fill("पोजीशन पेज खोलो");
  await page.getByTestId("jv-ask").press("Enter");
  await expect(page).toHaveURL(/\/app\/positions$/);
  await page.goto("/app/jarvis");
  await page.getByTestId("jv-lang").selectOption("en");
  errs.check();
});

test("jarvis: always listening on the Jarvis screen survives a refused start", async ({ page }) => {
  const errs = watchErrors(page);
  // a stand-in microphone whose start() throws once (Chrome does that while the previous
  // page's listener still holds the mic)
  await page.addInitScript(() => {
    const w = window as unknown as Record<string, unknown>;
    const recs: { live: boolean; onresult?: (e: unknown) => void; onend?: () => void }[] = [];
    let refuse = 1;
    class FakeRec {
      continuous = false;
      live = false;
      onresult?: (e: unknown) => void;
      onend?: () => void;
      start() {
        if (location.pathname.endsWith("/jarvis") && refuse-- > 0) throw new Error("InvalidStateError");
        this.live = true;
        recs.push(this);
      }
      stop() {
        if (!this.live) return;
        this.live = false;
        setTimeout(() => this.onend?.(), 10);
      }
      abort() {
        this.stop();
      }
    }
    w.SpeechRecognition = FakeRec;
    w.webkitSpeechRecognition = FakeRec;
    w.__say = (text: string) => {
      const r = [...recs].reverse().find((x) => x.live);
      r?.onresult?.({ resultIndex: 0, results: [Object.assign([{ transcript: text, confidence: 0.9 }], { isFinal: true })] });
      return !!r;
    };
  });
  // Jarvis on, as on the server (the test server has no AI key)
  await page.route(/\/jarvis(\?.*)?$/, jarvisOn);
  const asks: string[] = [];
  page.on("request", (r) => {
    if (r.url().endsWith("/jarvis/ask")) asks.push(r.postData() ?? "");
  });
  await login(page);
  await page.evaluate(() => {
    localStorage.setItem("jv-wake", "on");
    localStorage.setItem("jv-voice", "off");
  });
  await nav(page, "Jarvis");
  const say = (t: string) => page.evaluate((x) => (window as unknown as { __say: (t: string) => boolean }).__say(x), t);
  await expect.poll(() => say("Monkey what is the btc price"), { timeout: 8000 }).toBe(true);
  await expect.poll(() => asks.length).toBe(1);
  expect(asks[0]).toContain("what is the btc price");
  errs.check();
});

test("jarvis: the Jarvis screen hears at once when the other screens' listener is slow to let go", async ({ page }) => {
  const errs = watchErrors(page);
  // like Chrome: letting go of the mic takes a moment, and a listener started before the last
  // one has let go starts without an error but hears nothing (it used to need a tap)
  await page.addInitScript(() => {
    const w = window as unknown as Record<string, unknown>;
    const recs: { live: boolean; deaf: boolean; stopping: boolean; onresult?: (e: unknown) => void; onend?: () => void }[] = [];
    class FakeRec {
      continuous = false;
      live = false;
      deaf = false;
      stopping = false; // told to let go: hears nothing more, but still holds the mic
      onresult?: (e: unknown) => void;
      onend?: () => void;
      start() {
        this.deaf = recs.some((r) => r.live);
        this.live = true;
        recs.push(this);
      }
      stop() {
        if (!this.live || this.stopping) return;
        this.stopping = true;
        setTimeout(() => {
          this.live = false;
          this.onend?.();
        }, 1000);
      }
      abort() {
        this.stop();
      }
    }
    w.SpeechRecognition = FakeRec;
    w.webkitSpeechRecognition = FakeRec;
    w.__say = (text: string) => {
      const r = [...recs].reverse().find((x) => x.live && !x.stopping);
      if (!r || r.deaf) return false;
      r.onresult?.({ resultIndex: 0, results: [Object.assign([{ transcript: text, confidence: 0.9 }], { isFinal: true })] });
      return true;
    };
  });
  await page.route(/\/jarvis(\?.*)?$/, jarvisOn);
  const asks: string[] = [];
  page.on("request", (r) => {
    if (r.url().endsWith("/jarvis/ask")) asks.push(r.postData() ?? "");
  });
  await login(page);
  await page.evaluate(() => {
    localStorage.setItem("jv-wake", "on");
    localStorage.setItem("jv-voice", "off");
  });
  await nav(page, "Positions");
  await expect(page.getByTestId("jv-anywhere")).toBeVisible(); // the other screens' listener
  await nav(page, "Jarvis");
  const say = (t: string) => page.evaluate((x) => (window as unknown as { __say: (t: string) => boolean }).__say(x), t);
  await expect.poll(() => say("Monkey what is the gold price"), { timeout: 5000 }).toBe(true);
  await expect.poll(() => asks.length).toBe(1);
  expect(asks[0]).toContain("what is the gold price");
  errs.check();
});

test("jarvis: \"Monkey, …\" works from any screen: opens the chart and draws its own trend lines", async ({ page }) => {
  const errs = watchErrors(page);
  // a stand-in microphone: window.__say("…") is heard as one finished phrase
  await page.addInitScript(() => {
    const w = window as unknown as Record<string, unknown>;
    const recs: { continuous: boolean; onresult?: (e: unknown) => void; onend?: () => void; live: boolean }[] = [];
    class FakeRec {
      continuous = false;
      live = false;
      onresult?: (e: unknown) => void;
      onend?: () => void;
      start() {
        this.live = true;
        recs.push(this);
      }
      stop() {
        if (!this.live) return;
        this.live = false;
        setTimeout(() => this.onend?.(), 10);
      }
    }
    w.SpeechRecognition = FakeRec;
    w.webkitSpeechRecognition = FakeRec;
    w.__say = (text: string) => {
      const r = [...recs].reverse().find((x) => x.live);
      r?.onresult?.({ resultIndex: 0, results: [Object.assign([{ transcript: text, confidence: 0.9 }], { isFinal: true })] });
    };
  });
  await login(page);
  await page.evaluate(() => {
    localStorage.setItem("jv-wake", "on");
    localStorage.setItem("jv-voice", "off");
  });
  await nav(page, "Positions");
  await expect(page.getByTestId("jv-anywhere")).toContainText("Say “Monkey, …”");
  await page.evaluate(() => (window as unknown as { __say: (t: string) => void }).__say("Monkey open the BTC 1 minute chart and plot trendlines"));
  await expect(page).toHaveURL(/\/app\/trade\/BTCUSD\?res=1m$/);
  await expect(page.getByLabel("Resolution").first()).toHaveValue("1m");
  await expect(page.getByTestId("jv-anywhere")).toBeVisible(); // still listening on the new page
  await expect
    .poll(() => page.evaluate(() => localStorage.getItem("ta.draw.BTCUSD") ?? ""))
    .toContain("jv-tl-");
  // asked again: the new pair replaces the old one
  await page.evaluate(() => (window as unknown as { __say: (t: string) => void }).__say("Monkey draw trendlines"));
  await expect(page.getByText(/Jarvis drew \d trend line/).first()).toBeVisible();
  const ids = await page.evaluate(() =>
    (JSON.parse(localStorage.getItem("ta.draw.BTCUSD") ?? "[]") as { id: string }[]).map((d) => d.id).filter((i) => i.startsWith("jv-tl-")),
  );
  expect(ids.length).toBeGreaterThan(0);
  expect(ids.length).toBeLessThanOrEqual(4); // outer pair + short LH / HL pair
  // the Jarvis screen has its own listener: no pill there
  await nav(page, "Jarvis");
  await expect(page.getByTestId("jv-anywhere")).toHaveCount(0);
  errs.check();
});

test("jarvis: tabs, one section at a time, the tab survives a reload and opens from a link", async ({ page }) => {
  const errs = watchErrors(page);
  await login(page);
  await nav(page, "Jarvis");
  const tabs = page.getByTestId("jv-tabs");
  await expect(tabs.getByRole("tab")).toHaveText(["Live", "Activity", "Needs you", "Books", "Lab", /^Code/]);
  await expect(page.getByTestId("jv-tab-live")).toHaveAttribute("aria-selected", "true");
  await expect(page.getByTestId("jv-market")).toBeVisible();
  await expect(page.getByTestId("jv-lab")).toBeHidden();
  await expect(page.getByTestId("jv-tab-badge-code")).toHaveText("2"); // a draft to send, one to merge
  await page.getByTestId("jv-tab-lab").click();
  await expect(page.getByTestId("jv-lab")).toBeVisible();
  await expect(page.getByTestId("jv-market")).toBeHidden();
  await expect(page).toHaveURL(/\/jarvis#lab$/);
  await expect(page.getByTestId("jv-ask")).toBeVisible(); // asking works from every tab
  // talk in Hindi or Kannada; hands-free is on unless turned off; both remembered
  await expect(page.getByTestId("jv-lang")).toHaveValue("en");
  await page.getByTestId("jv-lang").selectOption("kn");
  const handsFree = page.getByTestId("jv-convo");
  if (await handsFree.count()) {
    await expect(handsFree).toBeChecked();
    await handsFree.uncheck();
  }
  const wake = page.getByTestId("jv-wake"); // always listening: needs Jarvis on (no key here)
  if (await wake.count()) {
    await expect(wake).not.toBeChecked();
    await wake.click();
    await expect(wake).not.toBeChecked();
  }
  await page.reload();
  await expect(page.getByTestId("jv-lang")).toHaveValue("kn");
  await expect(page.getByTestId("jv-lang").locator("option")).toHaveText(["English / mixed", "हिन्दी", "ಕನ್ನಡ"]);
  if (await handsFree.count()) await expect(handsFree).not.toBeChecked();
  await expect(page.getByTestId("jv-tab-lab")).toHaveAttribute("aria-selected", "true");
  await expect(page.getByTestId("jv-lab")).toBeVisible();
  await page.goto("/app/jarvis#code");
  await expect(page.getByTestId("jv-code")).toBeVisible();
  await expect(page.getByTestId("jv-lab")).toBeHidden();
  errs.check();
});

test("ticket: lots of 500, size from risk, take-profit at 1:2; Risk page preset for 100x", async ({
  page,
}) => {
  const errs = watchErrors(page);
  await login(page);
  await page.goto("/app/trade/BTCUSD");
  const mark = await markPrice(page);
  await page.locator('select[name="kind"]').selectOption("market");
  await page.getByLabel("Lot size (contracts)").fill("500");
  await page.getByLabel("Bracket (TP / SL)").check();
  // stop 100 below the mark: take-profit is set 200 above (1:2)
  await page.locator('input[name="sl"]').fill(String(Math.round(mark - 100)));
  // the take-profit follows the live entry at 1:2 from the stop
  const tp = Number(await page.locator('input[name="tp"]').inputValue());
  expect(tp).toBeGreaterThan(mark);
  await expect(page.getByTestId("rr")).toContainText("R:R 1:2.00");
  await expect(page.getByTestId("rr")).toContainText("after fees");
  // risk 60 USD at 0.1 USD per contract = 600 -> 500 (one lot)
  await page.getByRole("radio", { name: "Risk $" }).click();
  await page.getByLabel("Risk (USD)").fill("60");
  await expect(page.getByTestId("size-note")).toContainText(
    "500 contracts (1.00 lots)",
  );
  await page.getByRole("radio", { name: "Contracts" }).click();
  await expect(page.locator('input[name="size"]')).toHaveValue("500");
  await page.getByRole("button", { name: "One lot more" }).click();
  await expect(page.locator('input[name="size"]')).toHaveValue("1000");

  await nav(page, "Risk");
  await page.getByRole("button", { name: "100x, 500-contract lots" }).click();
  await expect(page.locator('input[name="max_leverage"]')).toHaveValue("100");
  await expect(page.locator('input[name="min_liq_distance_pct"]')).toHaveValue(
    "0.25",
  );
  await expect(
    page.getByRole("button", { name: /Save 7 changes/ }),
  ).toBeEnabled();
  await page.getByRole("button", { name: "Reset" }).click();
  errs.check();
});

test("chart drawings: trend line, horizontal line and box; kept after reload; select and delete", async ({
  page,
}) => {
  const errs = watchErrors(page);
  await login(page);
  await page.goto("/app/trade/BTCUSD");
  const chart = page.getByTestId("chart");
  await expect(chart.locator("canvas").first()).toBeVisible();
  await page.waitForTimeout(800);
  const box = (await chart.boundingBox())!;
  const click = async (fx: number, fy: number) => {
    await page.mouse.click(box.x + box.width * fx, box.y + box.height * fy);
    await page.waitForTimeout(150);
  };
  await page.getByTestId("draw-menu").click();
  await page.getByRole("button", { name: "Horizontal line" }).click();
  await click(0.3, 0.2);
  // a trend line can start left of the first candle (empty space)
  await page.getByTestId("draw-menu").click();
  await page.getByRole("button", { name: "Trend line" }).click();
  await expect(page.getByTestId("draw-hint")).toContainText("first point");
  await click(0.1, 0.45);
  await expect(page.getByTestId("draw-hint")).toContainText("second point");
  await click(0.5, 0.35);
  await page.getByTestId("draw-menu").click();
  await page.getByRole("button", { name: "Box", exact: true }).click();
  await click(0.55, 0.4);
  await click(0.7, 0.5);
  await expect(page.getByTestId("draw-hint")).toContainText("Selected");
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("draw-hint")).toContainText("3 drawings");
  await page.reload();
  await expect(page.getByTestId("draw-hint")).toContainText("3 drawings");
  // select the horizontal line by clicking on it elsewhere, then delete it
  await page.waitForTimeout(800);
  await click(0.6, 0.2);
  await expect(page.getByTestId("draw-hint")).toContainText("Selected");
  await page.getByRole("button", { name: "Delete", exact: true }).click();
  await expect(page.getByTestId("draw-hint")).toContainText("2 drawings");
  errs.check();
});

test("Risk page: risk:reward and default stop; ticket places the stop at the default", async ({
  page,
}) => {
  const errs = watchErrors(page);
  await login(page);
  await nav(page, "Risk");
  const box = page.getByTestId("sltp");
  await box.getByLabel("Risk part").fill("2");
  await box.getByLabel("Reward part").fill("10");
  await expect(box).toContainText("= 1 : 5");
  await expect(page.getByTestId("sltp-example")).toContainText("take-profit");
  await page.getByRole("button", { name: "Reset" }).click();

  await page.goto("/app/trade/BTCUSD");
  const mark = await markPrice(page);
  await page.locator('select[name="kind"]').selectOption("market");
  await page.getByLabel("Bracket (TP / SL)").check();
  await page
    .getByRole("button", { name: /Stop-loss at the default 0\.5%/ })
    .click();
  const sl = Number(await page.locator('input[name="sl"]').inputValue());
  expect(Math.abs(sl / mark - 0.995)).toBeLessThan(0.0005);
  await expect(page.getByTestId("rr")).toContainText("R:R 1:2.00");
  errs.check();
});

test("manual orders get the default stop-loss and take-profit unless changed", async ({
  page,
}) => {
  const errs = watchErrors(page);
  await login(page);
  await page.goto("/app/trade/BTCUSD");
  const mark = await markPrice(page);
  await page.locator('select[name="kind"]').selectOption("market");
  const bracket = page.getByLabel("Bracket (TP / SL)");
  await expect(bracket).toBeChecked();
  const sl = () => page.locator('input[name="sl"]').inputValue().then(Number);
  const tp = () => page.locator('input[name="tp"]').inputValue().then(Number);
  // the stop fills in once the Risk page's settings are there (until then no order can be sent)
  await expect(page.getByRole("button", { name: "Review buy order" })).toBeEnabled();
  // buy: stop 0.5% below (testnet default), take-profit at 1:2 above
  expect(Math.abs((await sl()) / mark - 0.995)).toBeLessThan(0.0006);
  expect(Math.abs((await tp()) / mark - 1.01)).toBeLessThan(0.0006);
  // sell: the automatic stop moves above
  await page.getByRole("radio", { name: "Sell / Short" }).click();
  expect((await sl()) / mark).toBeGreaterThan(1.004);
  // a typed stop stays; the take-profit follows it
  await page.locator('input[name="sl"]').fill(String(Math.round(mark + 200)));
  await expect(page.locator('input[name="sl"]')).toHaveValue(
    String(Math.round(mark + 200)),
  );
  expect(await tp()).toBeLessThan(mark - 300);
  // "Trail stop" is off unless ticked; ticked, the review says so
  const trail = page.getByLabel("Trail stop");
  await expect(trail).not.toBeChecked();
  await trail.check();
  const part = page.getByLabel(/Part profit \(50% at \+1R\)/);
  await expect(part).not.toBeChecked();
  await part.check();
  // the review shows the bracket
  await page.getByRole("button", { name: "Review sell order" }).click();
  await expect(page.getByRole("dialog")).toContainText("trailing");
  await expect(page.getByRole("dialog")).toContainText("part profit");
  await expect(page.getByRole("dialog")).toContainText("SL");
  await expect(page.getByRole("dialog")).toContainText("TP");
  await page.getByRole("button", { name: "Cancel" }).click();
  // reduce-only (a close) never carries a bracket
  await page.getByLabel("Reduce-only").check();
  await expect(bracket).toBeDisabled();
  await expect(bracket).not.toBeChecked();
  errs.check();
});

test("theme picker: black by default, others remembered", async ({ page }) => {
  await login(page);
  await expect(page.locator("html")).toHaveAttribute("data-theme", "black");
  await page.getByLabel("Theme").selectOption("aurora");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "aurora");
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "aurora");
  for (const t of ["ocean", "sunset", "light", "dark"]) {
    await page.getByLabel("Theme").selectOption(t);
    await expect(page.locator("html")).toHaveAttribute("data-theme", t);
  }
  await page.getByLabel("Theme").selectOption("black");
});

test("bot overview: the quality book says who is in it and that it is early", async ({
  page,
}) => {
  const errs = watchErrors(page);
  await login(page);
  await nav(page, "Bot");
  const book = page.getByTestId("quality-book");
  await expect(book).toContainText("Confluence with room");
  await expect(book).toContainText("of such runs still end in a loss");
  await expect(book).toContainText("watched, not in the book");
  await expect(book).toContainText("Too few trades to judge");
  await expect(page.getByTestId("entry-tags")).toContainText("Measured only");
  const old = page.getByTestId("old-years");
  // only the bots that are left, and none of them lost in every one of those years
  await expect(old).toContainText("No bot that lost in every one of these years is trading");
  await expect(old.getByTestId("old-bot")).toHaveCount(2);
  errs.check();
});

test("risk: how many lots make $1, tested without sending an order", async ({ page }) => {
  const errs = watchErrors(page);
  await login(page);
  await page.goto("/app/risk");
  const calc = page.getByTestId("lots-calc");
  await calc.getByLabel("Symbol").selectOption("BTCUSD");
  await expect(calc.getByTestId("lots-answer")).toContainText("1,000 lots = 1 BTC");
  await calc.getByLabel("when the price moves $").fill("10");
  await expect(calc.getByTestId("lots-answer")).toContainText("100 lots");
  const sent: string[] = [];
  page.on("request", (r) => r.method() === "POST" && sent.push(new URL(r.url()).pathname));
  await calc.getByRole("button", { name: /Test this size/ }).click();
  await expect(calc.getByTestId("lots-dry-run")).toContainText(/order value \$[\d,]+\.\d\d, margin \$[\d,.]+ at/);
  expect(sent.filter((p) => p.includes("/orders"))).toEqual([expect.stringMatching(/\/orders\/preview$/)]);
  errs.check();
});

test("bot: Claude's ideas shows what is on paper, the failures, and takes a request", async ({
  page,
}) => {
  const errs = watchErrors(page);
  await login(page);
  await nav(page, "Bot");
  await page.getByRole("tab", { name: "Claude's ideas", exact: true }).click();
  const desk = page.getByTestId("idea-desk");
  await expect(desk).toContainText("EMA 10 retest in a trend");
  await expect(desk).toContainText("of 30 trades to a verdict");
  await desk.getByRole("button", { name: /did not make it/ }).click();
  await expect(page.getByTestId("desk-failed")).toContainText("Loud fade");
  errs.check();
});

test("bot library opens a strategy's settings; a setting is saved", async ({
  page,
}) => {
  const errs = watchErrors(page);
  await login(page);
  await nav(page, "Bot");
  await page.getByRole("tab", { name: "Strategies" }).click();
  const card = page.locator("section.card", {
    hasText: "OB bands (uses vj_bayes_ob)",
  });
  await card.getByRole("button", { name: /Settings & backtest/ }).click();
  await expect(page).toHaveURL(/\/strategies\/ob_bands$/);
  const form = page.getByTestId("strategy-form-ob_bands");
  // strategies trade only TRADE_SYMBOLS (BTCUSD by default)
  await expect(
    form.getByLabel("Symbol", { exact: true }).locator("option"),
  ).toHaveText(["BTCUSD"]);
  const bars = form.getByLabel("Limit order valid (bars)", { exact: true });
  const next = (await bars.inputValue()) === "4" ? "5" : "4";
  await bars.fill(next);
  await form.getByRole("button", { name: /Save 1 change/ }).click();
  await expect(page.getByText(/1 setting saved/).first()).toBeVisible();
  await page.reload();
  await expect(
    page
      .getByTestId("strategy-form-ob_bands")
      .getByLabel("Limit order valid (bars)", { exact: true }),
  ).toHaveValue(next);
  errs.check();
});

test("multi-chart: 2 then 4 charts, each with its own symbol", async ({
  page,
}) => {
  const errs = watchErrors(page);
  await login(page);
  await page.goto("/app/trade/BTCUSD");
  await page.getByRole("link", { name: "Multi-chart" }).first().click(); // the chart's button
  await expect(page).toHaveURL(/\/app\/multichart$/);
  const grid = page.getByTestId("multichart");
  await expect(grid.getByTestId("chart")).toHaveCount(2);
  await page.getByRole("tab", { name: "2 × 2" }).click();
  await expect(grid.getByTestId("chart")).toHaveCount(4);
  // each panel has the icon rail; its symbol menu picks the panel's symbol
  const p1 = page.getByTestId("panel-1");
  await expect(p1.getByTestId("chart-rail")).toBeVisible();
  await p1.getByRole("button", { name: "Symbol menu" }).click();
  await page.getByRole("menu", { name: "Symbols" }).getByRole("menuitem", { name: "ETHUSD" }).click();
  await expect(page.getByTestId("panel-1")).toContainText("Chart · ETHUSD");
  await expect(page.getByTestId("panel-0")).toContainText("Chart · BTCUSD");
  await page.reload();
  await expect(page.getByTestId("panel-1")).toContainText("Chart · ETHUSD");
  await expect(
    page.getByRole("link", { name: "Multi-chart full window (new tab)" }),
  ).toHaveAttribute("target", "_blank");
  // from a chart's own full-screen tab: ▦ Multi-chart switches that tab to the multi-chart
  await page.goto("/app/chart/BTCUSD?res=7m");
  // the full screen's top line: back to Trade, live price, date and time
  await expect(page.getByRole("link", { name: "Back to Trade" })).toHaveAttribute(
    "href",
    "/app/trade/BTCUSD",
  );
  await expect(page.getByTestId("full-price")).toHaveText(/\d/);
  await expect(page.getByTestId("clock")).toHaveText(/\d:\d\d:\d\d(AM|PM)/);
  await expect(page.getByRole("link", { name: "TradeArena home" })).toHaveAttribute("href", "/app/");
  await page.getByRole("link", { name: "Multi-chart" }).click();
  await expect(page).toHaveURL(/\/app\/multichart\/full$/);
  await expect(page.getByTestId("multichart").getByTestId("chart")).toHaveCount(
    4,
  );
  await expect(page.getByRole("navigation", { name: "Main" })).toHaveCount(0);
  // a window of its own: the logo links home to the dashboard
  await expect(page.getByRole("link", { name: "TradeArena home" })).toHaveAttribute("href", "/app/");
  errs.check();
});

test("full-screen chart: symbol switches in place, chat window asks about the chart", async ({
  page,
}) => {
  const errs = watchErrors(page);
  await login(page);
  await page.goto("/app/chart/BTCUSD?res=7m");
  await expect(page.getByTestId("full-price")).toHaveText(/\d/);
  // a marker on the window: a page reload (the old way) would wipe it
  await page.evaluate(() => ((window as unknown as { kept: number }).kept = 1));
  await page.getByRole("button", { name: "Symbol menu" }).click();
  await page.getByRole("menu", { name: "Symbols" }).getByRole("menuitem", { name: "XAUTUSD" }).click();
  await expect(page).toHaveURL(/\/app\/chart\/XAUTUSD\?res=7m$/);
  await expect(page.locator(".full-sym-long")).toHaveText("XAUTUSD");
  expect(await page.evaluate(() => (window as unknown as { kept?: number }).kept)).toBe(1);
  // the floating chat: opens, asks about this chart, closes
  await page.getByRole("button", { name: "Show the Jarvis buttons" }).click();
  await page.getByRole("button", { name: "Ask Jarvis about this chart" }).click();
  const chat = page.getByTestId("chart-chat");
  await expect(chat).toContainText("XAUTUSD");
  await chat.getByLabel("Your question about the chart").fill("What is the price?");
  await chat.getByRole("button", { name: "Send" }).click();
  await expect(chat.locator(".chart-chat-msg.me")).toContainText("What is the price?");
  await expect(chat.locator(".chart-chat-msg.jv")).toContainText(/\d/);
  await chat.getByRole("button", { name: "Close the chat" }).click();
  await expect(chat).toHaveCount(0);
  // back to the app and home: switched in place too (no second boot of the app)
  await page.getByRole("link", { name: "Back to Trade" }).click();
  await expect(page).toHaveURL(/\/app\/trade\/XAUTUSD$/);
  await expect(page.getByRole("navigation", { name: "Main" }).first()).toBeVisible();
  expect(await page.evaluate(() => (window as unknown as { kept?: number }).kept)).toBe(1);
  errs.check();
});

test("commands page: every slash command, searchable", async ({ page }) => {
  const errs = watchErrors(page);
  await login(page);
  await nav(page, "Commands");
  await expect(page.getByText("/bot report week").first()).toBeVisible();
  await page.getByLabel("Search commands").fill("close");
  await expect(page.getByText("/close [btc|eth]")).toBeVisible();
  await expect(page.getByText("/bot report week")).toHaveCount(0);
  errs.check();
});

test("bot: ideas tab: scoreboard by type, its paper bots on / off, recent ideas with paper results", async ({ page }) => {
  const errs = watchErrors(page);
  await login(page);
  await nav(page, "Bot");
  await page.getByRole("tab", { name: "Ideas", exact: true }).click();
  // only the bots that trade ideas have a switch
  await expect(page.getByTestId("idea-confluence_wide")).toContainText("PAPER");
  await expect(page.getByTestId("idea-conviction_4h")).toBeVisible();
  await expect(page.getByTestId("idea-conviction_calm")).toContainText("BTCUSD");
  await expect(page.locator(".idea-type")).toHaveCount(3);
  await expect(page.getByTestId("idea-totals")).toContainText("5 ideas");
  await expect(page.getByText("target hit")).toHaveCount(2);
  await expect(page.getByText("+2.00R").first()).toBeVisible();
  // what the alerts learned: a losing kind says WAIT, a lesson can be turned off
  const learned = page.getByTestId("alert-learning");
  await expect(learned.locator("tr", { hasText: "FRVP POC" })).toContainText("says WAIT");
  await expect(learned.locator("tr", { hasText: "STRONG" })).toContainText("too early");
  await learned.getByRole("button", { name: "Turn off: Skip gold buys in the Asian night" }).click();
  await expect(learned).not.toContainText("Skip gold buys");
  await expect(learned).toContainText("Only with 3 timeframes agreeing");
  // the ones nobody took: what they would have made
  const missed = page.getByTestId("missed-ideas");
  await expect(missed).toContainText("2 of 2 missed ideas have finished: 1 would have hit the target, 1 the stop.");
  await expect(missed.locator("tr", { hasText: "Against the 4h trend" })).toContainText("+1.93R");
  await expect(page.getByText("would be stopped")).toHaveCount(1);
  await expect(page.getByText("would hit target")).toContainText("would hit target");
  await page.getByRole("group", { name: "Idea type" }).getByRole("button", { name: /Near miss/ }).click();
  await expect(page.getByText("No ideas of this type")).toBeVisible();
  await expect(page.getByRole("tab", { name: "By idea type" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await expect(page.getByText(/Judge one after 20 closed trades/)).toBeVisible();
  errs.check();
});

test("bot analysis tab: results by strategy and period switch", async ({
  page,
}) => {
  const errs = watchErrors(page);
  await login(page);
  await nav(page, "Bot");
  await page.getByRole("tab", { name: "Analysis" }).click();
  const card = page.locator("section.card", { hasText: "Results by strategy" });
  await expect(card).toBeVisible();
  await expect(
    card.getByText(/closed trades|No closed paper bot trades/).first(),
  ).toBeVisible();
  await card.getByRole("tab", { name: "All time" }).click();
  await card.getByRole("tab", { name: "Live" }).click();
  await expect(
    card.getByText(/closed trades|No closed live bot trades/).first(),
  ).toBeVisible();
  await expect(card.getByText("/ask paper")).toBeVisible();
  errs.check();
});

test("chart: FRVP volume profile drawing over a range, kept after reload", async ({
  page,
}) => {
  const errs = watchErrors(page);
  await login(page);
  await page.evaluate(() => localStorage.removeItem("ta.draw.BTCUSD"));
  await page.goto("/app/trade/BTCUSD");
  const chart = page.getByTestId("chart");
  await expect(chart.locator("canvas").first()).toBeVisible();
  await page.waitForTimeout(800);
  const box = (await chart.boundingBox())!;
  const click = async (fx: number, fy: number) => {
    await page.mouse.click(box.x + box.width * fx, box.y + box.height * fy);
    await page.waitForTimeout(150);
  };
  await page.getByTestId("draw-menu").click();
  await page.getByRole("button", { name: "Volume profile (FRVP)" }).click();
  await expect(page.getByTestId("draw-hint")).toContainText("range starts");
  await click(0.3, 0.5);
  await expect(page.getByTestId("draw-hint")).toContainText("range ends");
  await click(0.85, 0.5);
  await page.screenshot({ path: "test-results/frvp.png" });
  const saved = await page.evaluate(() =>
    localStorage.getItem("ta.draw.BTCUSD"),
  );
  expect(saved).toContain('"kind":"frvp"');
  await page.reload();
  expect(
    await page.evaluate(() => localStorage.getItem("ta.draw.BTCUSD")),
  ).toContain('"kind":"frvp"');
  // the live one: the last big swing, worked out from the candles as they come
  await page.evaluate(() => localStorage.removeItem("ta.draw.BTCUSD"));
  await page.reload();
  await page.getByTestId("draw-menu").click();
  await page
    .getByRole("button", {
      name: "FRVP: last big swing (auto, live)",
    })
    .click();
  await expect(
    page.getByText(/last big swing: found automatically/),
  ).toBeVisible();
  await expect(page.getByLabel("Resolution")).toHaveValue("30m");
  expect(
    await page.evaluate(() => localStorage.getItem("ta.draw.BTCUSD")),
  ).toContain('"auto":"pdh-tdl"');
  errs.check();
});

test("chart: drag a limit order's line to modify the order", async ({
  page,
}) => {
  const errs = watchErrors(page);
  await login(page);
  await nav(page, "Trade");
  const mark = await markPrice(page);
  const limit = Math.round(mark * 0.997); // close to the price: on screen
  await fillTicket(page, { kind: "limit", size: "1", limit: String(limit) });
  await page.getByRole("button", { name: "Review buy order" }).click();
  await page.getByRole("button", { name: "Place buy order" }).click();
  await expect(page.getByTestId("order-status")).toContainText("done");
  await page.getByRole("button", { name: "Close" }).click();
  const chart = page.getByTestId("chart");
  await expect(chart.locator("canvas").first()).toBeVisible();
  await chart.scrollIntoViewIfNeeded(); // after the ticket the page is scrolled down
  const orderAt = async () =>
    (
      (await (await page.request.get("/orders/open")).json()) as {
        id: number;
        limit_price: string;
      }[]
    ).find((o) => Math.abs(Number(o.limit_price) - limit) < 1);
  const order = await orderAt();
  expect(order).toBeTruthy();
  // the line is on the chart where the price is; drag it 40 px down (a lower limit)
  await expect
    .poll(() =>
      chart.evaluate(
        (el, p) =>
          (
            el as unknown as { priceToY?: (x: number) => number | null }
          ).priceToY?.(p) ?? null,
        limit,
      ),
    )
    .not.toBeNull();
  const y = (await chart.evaluate(
    (el, p) =>
      (el as unknown as { priceToY: (x: number) => number }).priceToY(p),
    limit,
  ))!;
  const box = (await chart.boundingBox())!;
  const x = box.x + box.width * 0.5;
  // the chart picks the new order up (live event or its 15 s refresh): the line is grabbable
  await expect
    .poll(
      async () => {
        await page.mouse.move(x, box.y + y + 1);
        await page.mouse.move(x, box.y + y);
        return chart.evaluate((el) => (el as HTMLElement).style.cursor);
      },
      { timeout: 20_000 },
    )
    .toBe("ns-resize");
  await page.mouse.down();
  await page.mouse.move(x, box.y + y + 20, { steps: 4 });
  await page.mouse.move(x, box.y + y + 40, { steps: 4 });
  await page.mouse.up();
  await expect(page.getByText(/buy limit moved to/).first()).toBeVisible();
  const after = (
    (await (await page.request.get("/orders/open")).json()) as {
      id: number;
      limit_price: string;
    }[]
  ).find((o) => o.id === order!.id)!;
  expect(Number(after.limit_price)).toBeLessThan(limit);
  // tidy up: cancel it from the Orders page
  await nav(page, "Orders");
  const row = page.locator(`tr[data-testid="order-${order!.id}"]`);
  await row.getByRole("button", { name: "Cancel" }).click();
  await expect(row).toHaveCount(0, { timeout: 15_000 });
  errs.check();
});

test("full-screen chart: order card with PnL, LONG through the sheet, close", async ({
  page,
}) => {
  const errs = watchErrors(page);
  await login(page);
  await page.goto("/app/chart/BTCUSD?res=30m");
  const card = page.getByTestId("chart-order");
  await expect(card).toBeVisible();
  // today's PnL in the top line (realized, open, total)
  await expect(page.getByTestId("co-realized")).toHaveText(/\$|—/);
  await expect(page.getByTestId("today-pnl")).toContainText("Total");
  await expect(card).toContainText("No BTCUSD position");
  await card.getByRole("button", { name: "Size plus" }).click();
  await card.getByRole("button", { name: "LONG", exact: true }).click();
  // the Quick Trade order sheet (preview, refusal fixes), hold to confirm
  const hold = page.locator(".qt-hold");
  await expect(hold).toBeEnabled();
  const box = (await hold.boundingBox())!;
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down();
  await page.waitForTimeout(1200);
  await page.mouse.up();
  await expect(page.getByText(/Placed ✓/).first()).toBeVisible();
  // the position with its live PnL, then Close
  const pos = page.getByTestId("co-position");
  await expect(pos).toContainText("LONG", { timeout: 15_000 });
  await expect(pos.locator(".co-upnl")).toHaveText(/\$/);
  // the section folds to one line (side, size, PnL) and opens again
  await pos.getByRole("button", { name: "Fold Position" }).click();
  await expect(pos.locator(".co-upnl-sum")).toHaveText(/\$/);
  await expect(pos.getByRole("button", { name: "Close", exact: true })).toHaveCount(0);
  await pos.getByRole("button", { name: "Open Position" }).click();
  await pos.getByRole("button", { name: "Close", exact: true }).click();
  await expect(card).toContainText("No BTCUSD position", { timeout: 15_000 });
  errs.check();
});

test("full-screen chart: icon rail, trading band, risk-$ sizing, daily limits, price alerts", async ({
  page,
}) => {
  const errs = watchErrors(page);
  await login(page);
  await page.setViewportSize({ width: 1400, height: 860 });
  await page.goto("/app/chart/BTCUSD?res=1m");
  const card = page.getByTestId("chart-order");
  await expect(card).toBeVisible();
  // the icon rail on the left, chart in the middle, trading panel on the right
  const rail = page.getByTestId("chart-rail");
  const railBox = (await rail.boundingBox())!;
  const chart = (await page.getByTestId("chart").boundingBox())!;
  const panel = (await card.boundingBox())!;
  expect(railBox.width).toBeLessThan(60);
  expect(railBox.x + railBox.width).toBeLessThanOrEqual(chart.x + 1);
  // the trading panel is a band above the chart; the chart takes the rest of the width
  expect(panel.y + panel.height).toBeLessThanOrEqual(chart.y + 1);
  expect(chart.width).toBeGreaterThan(1400 - 120);
  // short forms with the full name on hover; a layer toggles from the rail
  const trades = rail.getByRole("button", { name: "Show Trades" });
  await expect(trades).toHaveText("T");
  await trades.hover();
  await expect(page.getByRole("tooltip")).toContainText("Trades");
  const was = await trades.getAttribute("aria-pressed");
  await trades.click();
  await expect(trades).not.toHaveAttribute("aria-pressed", was!);
  // the timeframe menu flies out on hover; a pick changes the chart
  await rail.getByRole("button", { name: "Timeframe menu" }).hover();
  await page.getByRole("menu", { name: "Timeframes" }).getByRole("menuitem", { name: "7m" }).click();
  await expect(page).toHaveURL(/res=7m/);
  await expect(rail.getByRole("button", { name: "Timeframe menu" })).toHaveText("7m");
  // a menu opened by a click stays open while the mouse wanders, until a pick (owner: the
  // symbol list closed on the way to XAUUSD)
  const symBtn = rail.getByRole("button", { name: "Symbol menu" });
  await symBtn.click();
  const sb = (await symBtn.boundingBox())!;
  await page.mouse.move(sb.x + 400, sb.y + 300);
  await page.waitForTimeout(600);
  await expect(page.getByRole("menu", { name: "Symbols" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("menu", { name: "Symbols" })).toHaveCount(0);
  // ƒx opens the indicators & settings column (the chart narrows), and closes it
  await rail.getByRole("button", { name: "Indicators and settings" }).click();
  await expect(page.getByTestId("indicators-menu")).toBeVisible();
  await expect
    .poll(async () => (await page.getByTestId("chart").boundingBox())!.width)
    .toBeLessThan(chart.width - 100);
  await rail.getByRole("button", { name: "Indicators and settings" }).click();
  await expect(page.getByTestId("indicators-menu")).toBeHidden();
  // once used it gets out of the way: a plain click on the chart closes it (owner, 2026-12-23)
  await rail.getByRole("button", { name: "Indicators and settings" }).click();
  await expect(page.getByTestId("indicators-menu")).toBeVisible();
  const cb = (await page.getByTestId("chart").boundingBox())!;
  await page.mouse.click(cb.x + cb.width / 2, cb.y + cb.height / 3);
  await expect(page.getByTestId("indicators-menu")).toBeHidden();
  await expect(rail.getByRole("button", { name: "Indicators and settings" })).toHaveAttribute(
    "aria-pressed",
    "false",
  );
  // size by risk: $ to risk -> lots from the stop-loss distance
  await card.getByRole("button", { name: "Risk $" }).click();
  await card.getByLabel("Risk in dollars").fill("25");
  await expect(card.getByTestId("co-risk-lots")).toHaveText(/= \d+ lots/);
  await card.getByRole("button", { name: "Lots" }).click();
  await expect(card.getByLabel("Order size (lots)")).toBeVisible();
  // daily limits, levels and ideas start folded to one line each; a click opens them sideways
  // and the band remembers it
  const dayBox = card.getByTestId("co-day");
  await expect(dayBox).toBeVisible();
  await expect(dayBox).not.toContainText("Closed today");
  const before = (await dayBox.boundingBox())!.width;
  await dayBox.getByRole("button", { name: "Open Daily loss limit" }).click();
  await expect(dayBox).toContainText("Closed today");
  expect((await dayBox.boundingBox())!.width).toBeGreaterThan(before + 40);
  await expect(card.getByRole("link", { name: "set on Risk ↗" })).toHaveAttribute("href", "/app/risk");
  const ideasBox = page.getByTestId("co-ideas");
  await expect(ideasBox).toBeVisible();
  await expect(ideasBox).not.toContainText("ideas, not advice");
  await ideasBox.getByRole("button", { name: "Open Ideas" }).click();
  await expect(ideasBox).toContainText("ideas, not advice");
  await page.reload();
  await expect(page.getByTestId("co-ideas")).toContainText("ideas, not advice");
  await expect(card.getByTestId("co-day")).toContainText("Closed today");
  await page.getByTestId("co-ideas").getByRole("button", { name: "Fold Ideas" }).click();
  await expect(page.getByTestId("co-ideas")).not.toContainText("ideas, not advice");
  // a price alert: add, listed, delete
  await card.getByTestId("co-levels").getByRole("button", { name: "Open Nearest levels" }).click();
  const alerts = card.getByTestId("co-alerts");
  await alerts.getByLabel("Alert price").fill("123456");
  await alerts.getByRole("button", { name: "Add alert" }).click();
  await expect(alerts).toContainText("123,456");
  await alerts.getByRole("button", { name: /Delete alert/ }).click();
  await expect(alerts).not.toContainText("123,456");
  // the band collapses to one line (symbol, price, PnL) and opens again
  await card.getByRole("button", { name: "Collapse trading panel" }).click();
  await expect(card.getByRole("button", { name: "Show trading panel" })).toContainText("BTCUSD");
  await card.getByRole("button", { name: "Show trading panel" }).click();
  await expect(card.getByRole("button", { name: "LONG", exact: true })).toBeVisible();
  // the multi-chart window: the band starts collapsed, a click opens it
  await page.goto("/app/multichart/full");
  const band = page.getByTestId("chart-order");
  await expect(band.getByRole("button", { name: "Show trading panel" })).toBeVisible();
  await band.getByRole("button", { name: "Show trading panel" }).click();
  await expect(band.getByRole("button", { name: "SHORT", exact: true })).toBeVisible();
  await band.getByRole("button", { name: "Collapse trading panel" }).click();
  await expect(band.getByRole("button", { name: "Show trading panel" })).toBeVisible();
  errs.check();
});

test("time machine odds on the chart card (both sides) and in its order sheet", async ({ page }) => {
  const errs = watchErrors(page);
  const sent = await fakeOdds(page);
  await login(page);
  await page.setViewportSize({ width: 1400, height: 860 });
  await page.goto("/app/chart/BTCUSD?res=1m");
  const card = page.getByTestId("chart-order");
  const odds = card.getByTestId("co-odds");
  // before a side is picked: one short chip (target first, long and short); the better side marked
  const chip = odds.getByRole("button", { name: "Show the odds" });
  await expect(chip).toContainText("Odds 8h");
  await expect(chip).toContainText("L 41%");
  await expect(chip).toContainText("S 34%");
  await expect(chip.locator(".co-odds-best")).toContainText("L 41%");
  await expect(odds.getByTestId("co-odds-full")).toHaveCount(0);
  // a click opens the full read beside it on the same line: the band does not get taller
  const h0 = (await card.boundingBox())!.height;
  await chip.click();
  await expect(odds).toContainText("Long target first 41% · avg +0.12R · leans to the target");
  expect(Math.abs((await card.boundingBox())!.height - h0)).toBeLessThan(4);
  await expect(odds).toContainText("Short target first 34% · avg \u22120.21R · strongly to the stop");
  await expect(odds.getByTestId("co-odds-full").locator(".co-odds-best")).toContainText("Long"); // better by a real margin
  await expect(odds).not.toContainText("4130%");
  // the ask carries the price now and the distances the card shows
  const body = sent.both[0]!;
  expect(Number(body.entry)).toBeGreaterThan(0);
  const brk = (await card.locator(".co-brk").innerText()).replace(/,/g, "");
  const [sl, tp] = [/SL (\d+)/, /TP (\d+)/].map((r) => Number(brk.match(r)![1]));
  // (without a preset the stop is a % of the price, which ticks: within a few points)
  expect(Math.abs(Number(body.stop_dist) - sl!)).toBeLessThan(3);
  expect(Math.abs(Number(body.target_dist) - tp!)).toBeLessThan(5);
  expect(body.symbol).toBe("BTCUSD");
  // the price keeps ticking: no new ask for it (one per 30 s or when the distances change)
  await page.waitForTimeout(3000);
  expect(sent.both.length, JSON.stringify(sent.both)).toBe(1);
  // a symbol with no price yet (the seed has none for gold): no ask, no line, no error
  await page.goto("/app/chart/XAUTUSD?res=1m");
  await expect(page.getByTestId("chart-order")).toContainText("No XAUTUSD position");
  await page.waitForTimeout(1500);
  await expect(page.getByTestId("chart-order").getByTestId("co-odds")).toHaveCount(0);
  expect(sent.both.every((b) => b.symbol === "BTCUSD")).toBe(true);
  // LONG opens the order sheet; its line reads the server's percentages right
  await page.goto("/app/chart/BTCUSD?res=1m");
  await page.getByTestId("chart-order").getByRole("button", { name: "LONG", exact: true }).click();
  const line = page.getByTestId("odds-line");
  await expect(line).toContainText("Time Machine: Leans toward the target · target first 41%");
  await expect(line).toContainText("stop first 49% · still open 10% after 8 h · average +0.12R");
  expect(sent.one.at(-1)!.side).toBe("buy");
  errs.check();
});

test("time machine odds: no history means no line, and nothing breaks", async ({ page }) => {
  const errs = watchErrors(page);
  await login(page);
  await page.setViewportSize({ width: 1400, height: 860 });
  // the real server: the e2e seed has hours of candles, so it answers 422 (not enough history)
  const answered = page.waitForResponse(/\/stats\/odds\/both$/);
  await page.goto("/app/chart/BTCUSD?res=1m");
  expect((await answered).status()).toBe(422);
  await expect(page.getByTestId("chart-order").getByTestId("co-odds")).toHaveCount(0);
  await expect(page.getByTestId("chart-order").getByRole("button", { name: "LONG", exact: true })).toBeEnabled();
  errs.check();
});

test("smart money layer: a chart checkbox, its buy signal in the order card (Use, Debate)", async ({ page }) => {
  const errs = watchErrors(page);
  const seen = await fakeSmc(page);
  await login(page);
  await page.setViewportSize({ width: 1400, height: 860 });
  await page.goto("/app/chart/BTCUSD?res=1m");
  const card = page.getByTestId("chart-order");
  await expect(card).toBeVisible();
  // off by default: nothing asked, no row
  await page.waitForTimeout(800);
  expect(seen.smc).toEqual([]);
  await expect(card.getByTestId("co-smc")).toHaveCount(0);
  // the rail's SM switch turns it on (and says what the marks mean)
  const sw = page.getByTestId("chart-rail").getByRole("button", { name: "Show SMC" });
  await expect(sw).toHaveText("SM");
  await sw.click();
  await expect(sw).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByText(/SMC: Smart money on this timeframe/)).toBeVisible();
  // every word on the layer explained in the chart's ? Guide
  await page.getByTestId("chart-rail").getByRole("button", { name: "Zones guide" }).click();
  await expect(page.getByTestId("smc-guide")).toContainText("Fair value gap");
  await expect(page.getByTestId("smc-guide").locator("tbody tr")).toHaveCount(10);
  await page.getByTestId("chart-rail").getByRole("button", { name: "Zones guide" }).click();
  const row = card.getByTestId("co-smc");
  await expect(row).toContainText("▲ SMC Buy 2/3");
  await expect(row).toContainText("1m ·");
  // its track record beside it: the newest backtest and the paper trades (losing reads red)
  const rec = card.getByTestId("co-smc-record");
  await expect(rec).toHaveText("Backtest 1m: losing −0.40R · 2482 trades");
  await expect(rec).toHaveClass(/neg/);
  expect(seen.smc[0]).toContain("minutes=1");
  expect(seen.smc[0]).toContain("symbol=BTCUSD");
  // Debate: Jarvis argues both sides of this exact trade; it places nothing
  await row.getByRole("button", { name: "Debate the SMC signal 1m" }).click();
  await expect(page.getByText(/Jarvis is debating it, bull vs bear/)).toBeVisible();
  const d = seen.debate[0]!;
  expect(d).toMatchObject({ symbol: "BTCUSD", side: "buy", source: "SMC signal 1m" });
  expect(Number(d.stop)).toBeLessThan(Number(d.entry));
  expect(Number(d.target)).toBeGreaterThan(Number(d.entry));
  // Use: the order sheet opens on the buy side with the signal's stop (you still confirm)
  await row.getByRole("button", { name: "Use the SMC signal" }).click();
  await expect(page.getByTestId("odds-line")).toBeVisible();
  // the switch is remembered, and turning it off removes the row
  await page.reload();
  await expect(page.getByTestId("chart-order").getByTestId("co-smc")).toBeVisible();
  await page.getByTestId("chart-rail").getByRole("button", { name: "Show SMC" }).click();
  await expect(page.getByTestId("chart-order").getByTestId("co-smc")).toHaveCount(0);
  errs.check();
});

test("smart money: the real read on seeded candles answers without errors", async ({ page }) => {
  const errs = watchErrors(page);
  await login(page);
  await page.setViewportSize({ width: 1400, height: 860 });
  await page.goto("/app/chart/BTCUSD?res=1m");
  const answered = page.waitForResponse(/\/market\/smc\?/);
  await page.getByTestId("chart-rail").getByRole("button", { name: "Show SMC" }).click();
  const r = await answered;
  expect(r.status()).toBe(200);
  const j = await r.json();
  expect(j.minutes).toBe(1);
  expect(Array.isArray(j.events) && Array.isArray(j.gaps) && Array.isArray(j.signals)).toBe(true);
  errs.check();
});

test("strong signals: on the chart from the start, with a switch", async ({ page }) => {
  const errs = watchErrors(page);
  await login(page);
  await page.setViewportSize({ width: 1400, height: 860 });
  const answered = page.waitForResponse(/\/market\/strong-signals\?/);
  await page.goto("/app/chart/BTCUSD?res=1m");
  const j = await (await answered).json();
  expect(j.now).toBe("BUY");
  const near = j.signals.filter((s: { entry: number }) => s.entry > 1000);
  expect(near.map((s: { kind: string; call: string; status: string }) => `${s.kind} ${s.call} ${s.status}`)).toEqual([
    "calm BUY closed",
    "strong WAIT held",
    "strong BUY open",
  ]);
  const chip = page.getByTestId("chart-rail").getByRole("button", { name: /(Show|Hide) Strong/ });
  await expect(chip).toHaveAttribute("aria-pressed", "true");
  await chip.click();
  await page.reload();
  await expect(chip).toHaveAttribute("aria-pressed", "false");
  errs.check();
});

test("trade box: the running alert, with a switch that is kept", async ({ page }) => {
  const errs = watchErrors(page);
  await login(page);
  await page.setViewportSize({ width: 1400, height: 860 });
  const answered = page.waitForResponse(/\/market\/trade-box\?/);
  await page.goto("/app/chart/BTCUSD?res=1m");
  const { box } = await (await answered).json();
  expect([box.kind, box.side, box.entry, box.target]).toEqual(["strong", "buy", 50000, null]);
  const chip = page.getByTestId("chart-rail").getByRole("button", { name: /(Show|Hide) Trade box/ });
  await expect(chip).toHaveAttribute("aria-pressed", "true");
  await chip.click();
  await page.reload();
  await expect(chip).toHaveAttribute("aria-pressed", "false");
  errs.check();
});

test("one signal: how a device starts, and the layers come back", async ({ page }) => {
  const errs = watchErrors(page);
  await login(page);
  await page.setViewportSize({ width: 1400, height: 860 });
  await page.evaluate(() => localStorage.setItem("ta.chart.one-signal.v1", "")); // a new device
  await page.goto("/app/chart/BTCUSD?res=1m");
  const chip = (name: RegExp) => page.getByTestId("chart-rail").getByRole("button", { name });
  await expect(chip(/(Show|Hide) One signal/)).toHaveAttribute("aria-pressed", "true");
  await expect(chip(/(Show|Hide) Trade box/)).toHaveAttribute("aria-pressed", "true");
  for (const other of ["Strong", "Patterns", "Ideas", "SMC", "Zones", "Value area", "Auto trend"])
    await expect(chip(new RegExp(`(Show|Hide) ${other}`))).toHaveAttribute("aria-pressed", "false");
  await expect(page.getByTestId("trend-read")).toHaveText(/^BUY: ⚡ STRONG from 50,000/);
  await chip(/(Show|Hide) One signal/).click();
  await expect(chip(/(Show|Hide) Zones/)).toHaveAttribute("aria-pressed", "true");
  await expect(chip(/(Show|Hide) SMC/)).toHaveAttribute("aria-pressed", "false");
  await page.reload();
  await expect(chip(/(Show|Hide) One signal/)).toHaveAttribute("aria-pressed", "false");
  errs.check();
});

test("reversal patterns: an answer for every timeframe, with a switch", async ({ page }) => {
  const errs = watchErrors(page);
  await login(page);
  await page.setViewportSize({ width: 1400, height: 860 });
  const answered = page.waitForResponse(/\/market\/patterns\?/);
  await page.goto("/app/chart/BTCUSD?res=1m");
  const j = await (await answered).json();
  expect(j).toMatchObject({ symbol: "BTCUSD", minutes: 1 });
  expect(j.candles).toBeGreaterThan(100);
  const chip = page.getByTestId("chart-rail").getByRole("button", { name: /(Show|Hide) Patterns/ });
  await expect(chip).toHaveAttribute("aria-pressed", "true");
  // the newest one in words (or that there is none), also when none is in view
  const note = page.getByTestId("pattern-note");
  await expect(note).toHaveText(/^(1m: |Patterns 1m: none lately)/);
  await chip.click();
  await expect(note).toHaveCount(0);
  await chip.click();
  await expect(page.getByText(/Information, not a signal/)).toBeVisible();
  await chip.click();
  await page.reload();
  await expect(chip).toHaveAttribute("aria-pressed", "false");
  errs.check();
});

test("MACD: its own pane under the RSI, with a switch that is kept", async ({ page }) => {
  const errs = watchErrors(page);
  await login(page);
  await page.setViewportSize({ width: 1400, height: 860 });
  await page.goto("/app/chart/BTCUSD?res=1m");
  const chip = page.getByTestId("chart-rail").getByRole("button", { name: /(Show|Hide) MACD/ });
  await expect(chip).toHaveAttribute("aria-pressed", "true");
  // lightweight-charts: one price-axis canvas pair per visible pane
  const height = () =>
    page.evaluate(() => [...document.querySelectorAll(".tv-lightweight-charts tr")].filter((r) => r.clientHeight > 60).length);
  await expect.poll(height).toBe(3); // price, RSI, MACD
  await chip.click();
  await expect.poll(height).toBe(2);
  await page.reload();
  await expect(chip).toHaveAttribute("aria-pressed", "false");
  await expect.poll(height).toBe(2);
  await chip.click();
  await expect(page.getByText(/trading every cross lost after fees/)).toBeVisible();
  await expect.poll(height).toBe(3);
  errs.check();
});

test("big orders: walls and big trades on the chart, from the order book and the trades", async ({
  page,
}) => {
  const errs = watchErrors(page);
  await login(page);
  await page.setViewportSize({ width: 1400, height: 860 });
  await page.goto("/app/chart/BTCUSD?res=1m");
  const answered = page.waitForResponse(/\/market\/bigflow\?/);
  await page.getByTestId("chart-rail").getByRole("button", { name: "Show Big orders" }).click();
  const r = await answered;
  expect(r.status()).toBe(200);
  const j = await r.json();
  expect(j.walls.filter((w: { live: boolean }) => w.live).map((w: { side: string }) => w.side).sort()).toEqual(["buy", "sell"]);
  expect(j.trades.map((t: { side: string }) => t.side)).toEqual(["buy", "sell"]);
  // the switch stays on after a reload
  await page.reload();
  await expect(
    page.getByTestId("chart-rail").getByRole("button", { name: "Show Big orders" }),
  ).toHaveAttribute("aria-pressed", "true");
  errs.check();
});

test("chart: What's happening popup explains the chart in plain words, for free", async ({
  page,
}) => {
  const errs = watchErrors(page);
  await login(page);
  await page.setViewportSize({ width: 1400, height: 860 });
  await page.goto("/app/chart/BTCUSD?res=15m");
  const answered = page.waitForResponse(/\/market\/story\?/);
  await page.getByRole("button", { name: "Show the Jarvis buttons" }).click();
  await page.getByRole("button", { name: "What's happening on this chart" }).click();
  const r = await answered;
  expect(r.status()).toBe(200);
  const j = await r.json();
  expect(j.symbol).toBe("BTCUSD");
  expect(j.minutes).toBe(15);
  const box = page.getByTestId("chart-story");
  await expect(box.locator(".chart-story-head")).toHaveText(j.headline);
  await expect(box).toContainText("Big trades:");
  await expect(box).toContainText("Bottom line:");
  // a clear call: BUY, SELL or WAIT
  await expect(box.getByTestId("chart-story-call")).toHaveText(/^(BUY|SELL|WAIT) /);
  await expect(box).toContainText("free");
  // the launcher does not sit on the chat's launcher
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Show the Jarvis buttons" }).click();
  const a = await page.getByRole("button", { name: "What's happening on this chart" }).boundingBox();
  const b = await page.getByRole("button", { name: "Ask Jarvis about this chart" }).boundingBox();
  expect(a && b && a.y + a.height <= b.y).toBeTruthy();
  // today's AI spend pops out with them
  const spend = page.getByTestId("ai-spend-floating");
  await expect(spend).toHaveText(/^\$\d+\.\d\d of \$\d/);
  await spend.click();
  await expect(page).toHaveURL(/\/app\/jarvis$/);
  // on the Claude plan the pill shows the plan's busiest usage window, not dollars
  await page.route("**/jarvis/budget", (r) =>
    r.fulfill({
      contentType: "application/json",
      body: JSON.stringify({
        spent: 0, limit: 3,
        plan: {
          windows: [{ name: "5h", used: 23, resets_at: null, status: "allowed" }],
          top: { name: "5h", used: 23, resets_at: null, status: "allowed" },
          seen_at: 1, today: { calls: 4, input: 9000, output: 1000, cache_read: 0, api_usd: 0.2 },
        },
      }),
    }),
  );
  // every page's top bar shows it too, and it leads to Jarvis
  const topPill = page.getByTestId("ai-spend-top");
  await page.reload();
  await expect(topPill).toHaveText("Claude 5h 23%");
  await page.goBack();
  await page.getByRole("button", { name: "Show the Jarvis buttons" }).click();
  await expect(spend).toHaveText("Claude 5h 23%");
  errs.check();
});

test("multi-chart in a HUD theme: every panel's symbol and timeframe can be picked, and stay", async ({ page }) => {
  const errs = watchErrors(page);
  await login(page);
  await page.getByLabel("Theme").selectOption("astral-pulsar"); // blurred cards
  await page.goto("/app/multichart");
  await page.getByRole("tab", { name: "2 × 2" }).click();
  const size = page.viewportSize()!;
  const pick = async (panel: number, button: string, menu: string, item: string) => {
    const b = page.getByTestId(`panel-${panel}`).getByRole("button", { name: button });
    await b.click();
    const m = page.getByRole("menu", { name: menu });
    const at = (await b.boundingBox())!;
    const box = (await m.boundingBox())!;
    expect(Math.abs(box.x - (at.x + at.width))).toBeLessThan(3); // right beside its button
    expect(box.y + box.height).toBeLessThanOrEqual(size.height);
    await m.getByRole("menuitem", { name: item, exact: true }).click();
    await expect(m).toHaveCount(0);
  };
  for (const [i, res] of ["15m", "1h", "7m", "5m"].entries()) {
    await pick(i, "Timeframe menu", "Timeframes", res);
    await pick(i, "Symbol menu", "Symbols", i % 2 ? "ETHUSD" : "BTCUSD");
  }
  await page.reload();
  for (const [i, res] of ["15m", "1h", "7m", "5m"].entries()) {
    const p = page.getByTestId(`panel-${i}`);
    await expect(p).toContainText(`Chart · ${i % 2 ? "ETHUSD" : "BTCUSD"}`);
    await expect(p.getByRole("button", { name: "Timeframe menu" })).toHaveText(res);
  }
  errs.check();
});

test("a pop-up window opened from a card covers the whole screen in a HUD theme", async ({ page }) => {
  await login(page);
  await page.getByLabel("Theme").selectOption("astral-pulsar");
  await nav(page, "Bot");
  await page.getByRole("tab", { name: "Strategies" }).click();
  const card = page.locator("section.card", { hasText: "OB bands (uses vj_bayes_ob)" });
  await card.getByRole("button", { name: "LIVE", exact: true }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  const box = (await page.locator(".overlay").boundingBox())!;
  expect(box.x).toBe(0);
  expect(box.width).toBeGreaterThan(page.viewportSize()!.width - 20);
  await page.getByRole("button", { name: "Cancel" }).click();
  await page.getByLabel("Theme").selectOption("black");
});

test("full-screen chart in a HUD theme: the kill switch and the order sheet open on top", async ({ page }) => {
  await login(page);
  await page.getByLabel("Theme").selectOption("astral-pulsar");
  await page.goto("/app/chart/BTCUSD?res=7m");
  await page.getByRole("button", { name: /KILL SWITCH/i }).first().click();
  const top = (sel: string) =>
    page.locator(sel).evaluate((el) => {
      const r = el.getBoundingClientRect();
      const hit = document.elementFromPoint(r.x + r.width / 2, r.y + 20);
      return el.contains(hit) && r.right <= window.innerWidth && r.bottom <= window.innerHeight;
    });
  await expect(page.locator(".modal")).toBeVisible();
  expect(await top(".modal")).toBe(true);
  await page.keyboard.press("Escape");
  await expect(page.locator(".modal")).toHaveCount(0);
  await page.getByTestId("chart-order").getByRole("button", { name: /^LONG/ }).first().click();
  await expect(page.locator(".qt-sheet")).toBeVisible();
  expect(await top(".qt-sheet")).toBe(true);
});

test("ask window: Claude's answer says so, and the app's own reading steps in when Claude can't", async ({ page }) => {
  await login(page);
  const asked: Record<string, unknown>[] = [];
  await page.route("**/jarvis/ask", async (r) => {
    asked.push(r.request().postDataJSON());
    const n = asked.length;
    await r.fulfill({ json: { id: 900 + n, status: n === 3 ? "done" : "queued" } });
  });
  const task = (o: object) => ({ json: { status: "done", trigger: "ask", answer: null, error: null, ...o } });
  await page.route("**/jarvis/tasks/901", (r) => r.fulfill(task({ answer: "**WAIT**: below resistance. BUY above 50,200." })));
  await page.route("**/jarvis/tasks/902", (r) => r.fulfill(task({ status: "failed", error: "usage limit reached" })));
  await page.route("**/jarvis/tasks/903", (r) =>
    r.fulfill(task({ trigger: "learned", answer: "Buyers are in control. A BUY / SELL is up to you." })),
  );
  await page.goto("/app/trade/BTCUSD");
  // on a computer the button is in the top bar, beside the time
  const show = page.getByRole("button", { name: "Show the Jarvis buttons" });
  await expect(show).toBeVisible();
  const b = (await show.boundingBox())!;
  const clock = (await page.locator("header.top .clock").boundingBox())!;
  expect(b.y + b.height).toBeLessThan(60);
  expect(clock.x - (b.x + b.width)).toBeGreaterThanOrEqual(0);
  expect(clock.x - (b.x + b.width)).toBeLessThan(20);
  await show.click();
  await page.getByRole("button", { name: "Ask Jarvis about this chart" }).click();
  const chat = page.getByTestId("chart-chat");
  await chat.getByRole("button", { name: "Buy or sell now?" }).click();
  const answers = chat.locator(".chart-chat-msg.jv");
  await expect(answers.nth(0)).toContainText("Claude");
  await expect(answers.nth(0).locator(".chart-chat-call")).toHaveText("WAIT");
  await expect(answers.nth(0)).not.toContainText("**");
  expect((await chat.boundingBox())!.y).toBeGreaterThanOrEqual(b.y + b.height); // under the button
  expect(asked[0]).toMatchObject({ chat: true, chart: { symbol: "BTCUSD" } });
  await chat.getByRole("button", { name: "Buy or sell now?" }).click();
  await expect(answers.nth(1)).toContainText("Claude could not answer (usage limit reached)");
  await expect(answers.nth(1)).toContainText("app data, no AI");
  await expect(answers.nth(1).locator(".chart-chat-call")).toHaveCount(0);
  expect(asked[2]).toMatchObject({ free: true });
  // the full-screen chart and the multi-chart window have it in their top line too
  for (const path of ["/app/chart/BTCUSD?res=7m", "/app/multichart/full", "/app/trade/BTCUSD"]) {
    await page.goto(path);
    const btn = page.locator(".dock-btn"); // a menu on a full-screen chart, else straight to Ask
    await expect(btn).toBeVisible();
    expect((await btn.boundingBox())!.y, path).toBeLessThan(60);
    // and it never pushes KILL SWITCH off the top line on a laptop
    // (letters wider than ours too: another computer's font)
    for (const [width, spacing] of [1100, 1280, 1366, 1440, 1600].flatMap((w) => [[w, ""], [w, "1.2px"]] as const)) {
      await page.setViewportSize({ width, height: 800 });
      await page.evaluate((v) => {
        for (const e of document.querySelectorAll<HTMLElement>("header.top *, .full-strip *, .multi-bar *")) e.style.letterSpacing = v;
      }, spacing);
      const k = (await page.locator("button.kill").first().boundingBox())!;
      expect(k.y, `${path} ${width}`).toBeLessThan(40);
      expect(k.x + k.width, `${path} ${width}`).toBeLessThanOrEqual(width);
    }
  }
});

test("stays logged in: several tabs renew the login together, and a dead connection is no logout", async ({ page }) => {
  await login(page);
  const tabs = [page, await page.context().newPage(), await page.context().newPage()];
  const home = (p: typeof page) => p.getByRole("button", { name: "Kill switch" }).first();
  for (const p of tabs) await p.goto("/app/positions");
  // the short login ran out (a laptop that slept): every tab wakes up and renews at once
  for (let i = 0; i < 3; i++) {
    await page.context().clearCookies({ name: "sid" });
    await Promise.all(tabs.map((p) => p.reload()));
    for (const p of tabs) await expect(home(p)).toBeVisible();
  }
  // no answer from the server while the app opens: it waits, then carries on by itself
  await page.route("**/auth/me", (r) => r.abort());
  await page.reload();
  await expect(page.getByText("Can't reach the server. Trying again…")).toBeVisible();
  await page.unroute("**/auth/me");
  await expect(home(page)).toBeVisible();
});

test("leaderboard: which symbol each strategy traded, and the size the P&L is at", async ({ page }) => {
  await login(page);
  const card = page.locator(".card", { has: page.getByTestId("bot-leaderboard") });
  const row = card.locator("tbody tr", { hasText: "OB bands" });
  await expect(row.getByTestId("leader-symbols")).toContainText("BTCUSD");
  await expect(row.getByTestId("leader-symbols")).toContainText("ETHUSD");
  await expect(card.getByTestId("paper-size")).toContainText("BTC 1,000 lots");
  await expect(card.getByTestId("paper-size")).toContainText("gold 10,000 lots");
});

test("dashboard: the missed ideas card, and its link to the whole table", async ({ page }) => {
  const errs = watchErrors(page);
  await login(page);
  const card = page.getByTestId("missed-card");
  await expect(card).toContainText("2 of 2 missed ideas have finished");
  await expect(card).toContainText("If you took them all+$228.85+0.76R · 2 trades");
  await expect(card).toContainText("Best type: False break +$579.00 · worst: Retest −$350.15");
  await expect(card.getByTestId("room-line")).toHaveText(
    "1 of 1 stopped ideas were 1R or more ahead first. With room (stop 4 times as far, a quarter of the lots, trailing), the same 2 ideas: +$390.00 instead of +$228.85 (1 still running).",
  );
  await expect(card.locator("li")).toHaveCount(2);
  await page.getByRole("link", { name: "All ideas →" }).click();
  await expect(page.getByTestId("missed-ideas")).toBeVisible();
  errs.check();
});

test("the confirmation test: its settings are saved, its line is on the chart", async ({ page }) => {
  const errs = watchErrors(page);
  await login(page);
  await page.setViewportSize({ width: 1400, height: 860 });
  await page.route("**/market/confirm?**", async (r) => {
    const j = await (await r.fetch()).json();
    const w = { side: "buy", state: "watch", time: 1, price: 50000, stop: 49700, seen: 12, candles: 30, entry: null, stop_now: null, decided: null, closed: null, exit: null, r: null, note: "" };
    await r.fulfill({ json: { ...j, watch: w } });
  });
  await page.goto("/app/chart/BTCUSD?res=7m");
  await expect(page.getByTestId("confirm-line")).toHaveText("🧪 Test: Watching 50,000 (BUY, candle 12 of 30)");
  await page.getByTestId("chart-rail").getByRole("button", { name: "Indicators and settings" }).click();
  await page.getByRole("button", { name: /^Indicators \(/ }).click();
  const form = page.getByTestId("confirm-settings");
  await expect(form).toContainText("paper only");
  await form.getByLabel(/Cancel after/).fill("2");
  await expect(form.getByRole("button", { name: "Save" })).toBeDisabled();
  await form.getByLabel(/Cancel after/).fill("60");
  await form.getByRole("button", { name: "Save" }).click();
  await expect.poll(async () => (await (await page.request.get("/market/confirm")).json()).settings.candles).toBe(60);
  await expect(form.getByRole("button", { name: "Save" })).toBeDisabled();
  errs.check();
});

test("chart: the candles missed while the line was down are loaded again", async ({ page }) => {
  let drop: () => Promise<void> = async () => undefined;
  await page.routeWebSocket(/\/stream/, (ws) => {
    ws.connectToServer();
    drop = () => ws.close();
  });
  let loads = 0;
  page.on("request", (r) => {
    const u = new URL(r.url());
    if (u.pathname === "/market/candles" && u.searchParams.get("resolution") === "7m" && u.searchParams.get("limit") !== "2") loads += 1;
  });
  await login(page);
  await page.goto("/app/chart/BTCUSD?res=7m");
  await expect(page.getByTestId("trend-read")).toBeVisible();
  await expect.poll(() => loads).toBe(1);
  await page.waitForTimeout(500); // the first connection is not a drop
  expect(loads).toBe(1);
  await drop();
  await expect.poll(() => loads, { timeout: 10_000 }).toBe(2);
});
