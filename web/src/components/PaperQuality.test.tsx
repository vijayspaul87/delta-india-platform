// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import { PaperQuality } from "./PaperQuality";

const board = (on: boolean) => ({
  on,
  best: [
    { strategy: "a", name: "STRONG" },
    { strategy: "b", name: "Wide" },
  ],
  held: [{ strategy: "ob_bands", name: "OB bands", n: 4, saved: 3, missed: 1 }],
});

test("says who trades and what was held back, and switches", async () => {
  let on = true;
  const f = vi.fn(async (_u: string, init?: RequestInit) => {
    if (init?.method === "PUT") on = JSON.parse(String(init.body)).on;
    return new Response(JSON.stringify(board(on)), { status: 200, headers: { "content-type": "application/json" } });
  });
  vi.stubGlobal("fetch", f);
  const changed = vi.fn();
  render(<PaperQuality onChange={changed} />);
  const el = await screen.findByTestId("paper-quality");
  expect(el.textContent).toContain("Only STRONG and Wide open paper trades");
  expect(el.textContent).toContain("OB bands: 4 held back · 3 would have hit the stop, 1 the target");
  fireEvent.click(screen.getByRole("button", { name: "Turn off" }));
  await waitFor(() => expect(el.textContent).toContain("Every paper bot may trade."));
  expect(changed).toHaveBeenCalled();
  vi.unstubAllGlobals();
});
