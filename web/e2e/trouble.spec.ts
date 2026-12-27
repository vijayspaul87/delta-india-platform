import { expect, test } from "@playwright/test";
import { login } from "./helpers";

// a screen that could not load must never look like an empty one (Impeccable: "distinguish no
// results from failure"): "No open positions" with a trade running is the dangerous one
test("positions that fail to load never read as none, and Try again brings them back", async ({ page }) => {
  await login(page);
  let down = true;
  let blocked = 0;
  await page.route(/\/(positions|orders\/open)(\?.*)?$/, async (r) => {
    if (!down || r.request().resourceType() === "document") return r.fallback();
    blocked += 1;
    await r.fulfill({ status: 503, json: { detail: "database is away" } });
  });
  for (const path of ["/app/", "/app/positions", "/app/orders"]) {
    await page.goto(path);
    await expect(page.getByText(/Couldn't load your (positions|open orders)\. This does not mean there are none/).first(), path).toBeVisible();
    await expect(page.getByText(/^No open (positions|orders)\.$/), path).toHaveCount(0);
  }
  await page.goto("/app/chart/BTCUSD?res=7m");
  const card = page.getByTestId("chart-order");
  await expect(card).toContainText("Couldn't load your position.");
  await expect(card).not.toContainText("No BTCUSD position");
  expect(blocked).toBeGreaterThan(3);
  // back only once the button is pressed: the page's own refresh could bring it back first
  await card.getByRole("button", { name: "Try again" }).hover();
  await page.mouse.down();
  down = false;
  await page.mouse.up();
  await expect(card).toContainText("No BTCUSD position");
});

test("a lost live feed is said on every screen, the full-screen chart included", async ({ page }) => {
  await login(page);
  await expect(page.getByTestId("live-status")).toHaveCount(0); // all well: no line
  await page.routeWebSocket(/\/stream/, (ws) => ws.close());
  for (const path of ["/app/chart/BTCUSD?res=7m", "/app/multichart/full", "/app/positions"]) {
    await page.goto(path);
    await expect(page.getByTestId("live-status"), path).toContainText("Not connected for", { timeout: 12_000 });
  }
});

test("chart order band: one slim row; a folded tile opens on a click anywhere", async ({ page }) => {
  await login(page);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/app/chart/BTCUSD?res=7m");
  const card = page.getByTestId("chart-order");
  await expect(card.getByTestId("co-day")).toContainText("left");
  expect((await card.boundingBox())!.height).toBeLessThan(80);
  // the order's buttons share the row with the size, and nothing runs into the tiles
  const [size, short, day] = await Promise.all(
    [card.getByLabel("Order size (lots)"), card.getByRole("button", { name: "SHORT", exact: true }), card.getByTestId("co-day")].map(
      async (l) => (await l.boundingBox())!,
    ),
  );
  expect(Math.abs(size!.y - short!.y)).toBeLessThan(3);
  expect(short!.x + short!.width).toBeLessThan(day!.x);
  await card.getByTestId("co-day").getByText("left").click();
  await expect(card.getByTestId("co-day")).toContainText("Closed today");
});
