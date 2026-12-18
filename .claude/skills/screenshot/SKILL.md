---
name: screenshot
description: Take screenshots of the TradeArena web app (desktop or phone) from the e2e test server with seeded data, to show the owner a change. Use when the owner asks to see a screen or after a visible change.
---

# Screenshot the app

1. Rebuild first: `(cd web && npm run build)` - the e2e server serves web/dist.
2. Seeded data lives in api/tests/e2e_server.py; add rows there if the screen would be empty
   (and keep the e2e assertions passing). Use the default seed size; a large
   `E2E_SEED_MINUTES` breaks the strategies-board test.
3. Write a throwaway spec `web/e2e/zz-shot.spec.ts` (never commit it):
```ts
import { test } from "@playwright/test";
import { login, nav } from "./helpers";

test("shot", async ({ page }) => {
  await page.setViewportSize({ width: 1400, height: 1000 });
  await login(page);
  await nav(page, "Bot");                       // left-rail name
  await page.getByRole("tab", { name: "Autopilot", exact: true }).click();
  const el = page.getByTestId("ap-journal");    // a data-testid; or page for full screen
  await el.waitFor();
  await el.screenshot({ path: "<scratchpad>/NN-name.png" });
});
```
   Phone: run with `--project=android` (no viewport line).
4. Run it with the services up (`bash scripts/check.sh` exports them, or set
   DELTA_TEST_PG_DSN / DELTA_TEST_REDIS_URL):
   `(cd web && npx playwright test --trace off --project=desktop zz-shot)`
5. Delete the spec. Look at the image yourself (Read) before sending; fix what looks wrong
   (squeezed layout, "5E+4", "$-5", empty values).
6. Send it with SendUserFile and a one-line caption; say when the data is test data.
   Number files on from the last screenshot of the session.
