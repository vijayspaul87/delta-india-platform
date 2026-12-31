import { expect, type APIRequestContext, type Page } from "@playwright/test";

export async function totp(request: APIRequestContext): Promise<string> {
  const r = await request.get("/__e2e__/totp");
  expect(r.ok()).toBeTruthy();
  return ((await r.json()) as { code: string }).code;
}

export async function expireStepUp(request: APIRequestContext): Promise<void> {
  expect((await request.post("/__e2e__/expire-stepup")).ok()).toBeTruthy();
}

/** Collects console errors and CSP violations; call check() at the end of a test. */
export function watchErrors(page: Page) {
  const errors: string[] = [];
  page.on("console", (m) => {
    const t = m.text();
    // expected API refusals (403 step-up, 401 before login) are logged by the browser as
    // failed resources; everything else is a real error
    if (
      m.type() === "error" &&
      !/Failed to load resource: the server responded with a status of (401|403|422)/.test(
        t,
      )
    )
      errors.push(t);
  });
  page.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`));
  return {
    check: () => expect(errors, errors.join("\n")).toEqual([]),
  };
}

export async function login(page: Page): Promise<void> {
  // the tests were written for critical-only pop-ups (important ones would cover buttons)
  await page.addInitScript(() => {
    if (!localStorage.getItem("ta.sounds"))
      localStorage.setItem(
        "ta.sounds",
        JSON.stringify({ sound: true, vibrate: true, popups: "critical" }),
      );
    // ...and for charts with their layers on (a device starts with One signal; its own test)
    localStorage.setItem("ta.chart.one-signal.v1", localStorage.getItem("ta.chart.one-signal.v1") ?? "1");
    // ...and for charts without the live FRVP (on by default now; its own test turns it on)
    if (localStorage.getItem("ta.chart.livefrvp") === null)
      localStorage.setItem("ta.chart.livefrvp", "0");
  });
  await page.goto("/app/");
  await page.getByLabel("Username").fill("e2e");
  await page.getByLabel("Authenticator code").fill(await totp(page.request));
  await page.getByRole("button", { name: "Sign in with code" }).click();
  await expect(page.getByRole("link", { name: "TradeArena" })).toBeVisible();
}

/** Answer the step-up prompt with a fresh code. */
export async function answerStepUp(page: Page): Promise<void> {
  const dialog = page.getByRole("dialog", { name: "Confirm it's you" });
  await expect(dialog).toBeVisible();
  await dialog.getByLabel("Authenticator code").fill(await totp(page.request));
  await dialog.getByRole("button", { name: "Confirm with code" }).click();
  await expect(dialog).toBeHidden();
}

export async function markPrice(page: Page): Promise<number> {
  const mark = page.getByTestId("mark");
  await expect(mark).not.toHaveText("—");
  return Number((await mark.textContent())!.replace(/,/g, ""));
}

export async function nav(page: Page, name: string): Promise<void> {
  const link = page.locator("nav.nav").getByRole("link", { name, exact: true });
  if (!(await link.isVisible()))
    await page.locator("nav.nav .nav-more").click();
  await link.click();
}

/** Time Machine answers in the server's real shape (percentages, not fractions). The e2e seed
 * has hours of candles, the odds need 5+ days: the real numbers are tested in
 * api/tests/test_stats_api.py. Returns the request bodies sent. */
export async function fakeOdds(page: Page) {
  const side = (target_first: number, avg_r: number, verdict: string) => ({
    replays: 10000, hours: 8, rr: 2, target_first, stop_first: 100 - target_first - 9.5,
    neither: 9.5, green: target_first, avg_r, verdict, text: `${verdict}. Not a prediction.`,
    history: { days: 58, target: 20, stop: 30, neither: 8, avg_r },
  });
  const sent = { both: [] as Record<string, number | string>[], one: [] as Record<string, number | string>[] };
  await page.route(/\/stats\/odds\/both$/, async (route) => {
    sent.both.push(route.request().postDataJSON());
    await route.fulfill({ json: { symbol: "BTCUSD", hours: 8,
      long: side(41.3, 0.12, "Leans toward the target"),
      short: side(33.8, -0.21, "Strongly toward the stop") } });
  });
  await page.route(/\/stats\/odds$/, async (route) => {
    sent.one.push(route.request().postDataJSON());
    await route.fulfill({ json: side(41.3, 0.12, "Leans toward the target") });
  });
  return sent;
}

/** The SMC layer with a fresh BUY at the price now (the real read, plus one signal), and the
 * Debate button's asks. Returns the requests seen. */
export async function fakeSmc(page: Page) {
  const seen = { smc: [] as string[], debate: [] as Record<string, number | string>[] };
  await page.route(/\/market\/smc\?/, async (route) => {
    seen.smc.push(route.request().url());
    const real = await (await route.fetch()).json();
    const px = Number(real.price) || 50000;
    const bar = Number(real.last_bar) || Math.floor(Date.now() / 60000) * 60 - 60;
    const risk = Math.round(px * 0.004);
    await route.fulfill({ json: { ...real, symbol: "BTCUSD", price: px, last_bar: bar, trend: "up",
      gaps: [{ side: "up", top: px - risk / 2, btm: px - risk, since: bar - 600 }],
      range: { high: px + 3 * risk, low: px - 3 * risk, eq: px, zone: "discount" },
      signals: [{ time: bar, close_time: bar + real.minutes * 60, side: "buy", entry: px,
        stop: px - risk, risk_points: risk, target_2r: px + 2 * risk, target_4r: px + 4 * risk,
        trend: "up", status: "idea", score: 2, max: 3, why: "structure up, back into a fair value gap",
        zone: { top: px - risk / 2, btm: px - risk, since: bar - 600 } }],
      record: { minutes: real.minutes, tested: true,
        lab: { run: 3, verdict: "losing", trades: 2482, avg_r: -0.4, win_rate: 22 } } } });
  });
  await page.route(/\/jarvis\/debate$/, async (route) => {
    seen.debate.push(route.request().postDataJSON());
    await route.fulfill({ json: { id: 77, status: "queued" } });
  });
  return seen;
}
