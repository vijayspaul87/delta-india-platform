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
