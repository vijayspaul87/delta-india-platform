// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Strategy } from "../api";
import { paperVsLive, TwoSettings } from "./Strategies";
import type { StrategySchema } from "../components/StrategyForm";

const schema: StrategySchema = {
  fields: [
    { key: "trail_atr", label: "Trail", kind: "float", group: "Exits", min: 0, max: 50, step: 0.5 },
    { key: "htf", label: "Trend", kind: "select", group: "Exits", options: [60, 240], labels: { "60": "1h", "240": "4h" } },
    { key: "strong", label: "Strong", kind: "bool", group: "Exits" },
  ],
  defaults: { trail_atr: 10, htf: 240, strong: true },
};
const strategy = (state: string) =>
  ({ name: "mtf", state, paused: false, schema, params: { trail_atr: 10 }, paper_params: { trail_atr: 8 } }) as unknown as Strategy;

let calls: [string, string][] = [];
const show = (state: string) => {
  calls = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit) => {
      calls.push([`${init.method} ${url}`, String(init.body)]);
      return new Response("{}", { status: 200, headers: { "content-type": "application/json" } });
    }),
  );
  render(<TwoSettings s={strategy(state)} onSaved={() => {}} />);
};
const trail = () => screen.getByLabelText("Trail") as HTMLInputElement;
const save = async () => {
  fireEvent.change(trail(), { target: { value: "6" } });
  await act(async () => {
    fireEvent.click(screen.getByText("Save 1 change"));
  });
};

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("paper and live settings", () => {
  it("says what differs, in words", () => {
    expect(paperVsLive(schema, {}, { trail_atr: 8, htf: 60, strong: false })).toEqual([
      "Trail: paper 8, live 10",
      "Trend: paper 1h, live 4h",
      "Strong: paper off, live on",
    ]);
    expect(paperVsLive(schema, {}, { trail_atr: 10 })).toEqual([]);
  });

  it("opens on the paper settings for a paper strategy and saves only those", async () => {
    show("paper");
    expect(trail().value).toBe("8");
    expect(screen.getByRole("tab", { selected: true }).className).toBe("on");
    expect(screen.getByRole("tab", { selected: true }).textContent).toBe("Paper settings");
    await save();
    expect(calls).toHaveLength(1);
    expect(calls[0]![0]).toBe("PUT /strategies/mtf/paper-params");
    expect(calls[0]![1]).toContain('"trail_atr":6');
  });

  it("opens on the live settings for a live strategy and saves only those", async () => {
    show("live");
    expect(trail().value).toBe("10");
    await save();
    expect(calls[0]![0]).toBe("PUT /strategies/mtf/params");
  });

  it("an unsaved live edit does not follow to the paper form", () => {
    show("live");
    fireEvent.change(trail(), { target: { value: "6" } });
    fireEvent.click(screen.getByText("Paper settings"));
    expect(trail().value).toBe("8");
  });
});
