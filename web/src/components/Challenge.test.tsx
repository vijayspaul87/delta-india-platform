// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Challenge, leaderText, type Board } from "./Challenge";

const board: Board = {
  days: 30,
  app: { trades: 12, wins: 5, total_r: 3, avg_r: 0.25 },
  you: { trades: 11, wins: 6, total_r: 6.6, avg_r: 0.6 },
  leader: "you",
  min_trades: 10,
  unscored: 2,
  duels: [
    { trade_key: "a", symbol: "BTCUSD", side: "buy", you_r: 3, app_r: 2, winner: "you", created_at: "2026-12-20T10:00:00Z", reason: "You made more" },
    { trade_key: "b", symbol: "XAUTUSD", side: "sell", you_r: -1, app_r: 2, winner: "app", created_at: "2026-12-19T10:00:00Z", reason: "You were on the right side but lost" },
  ],
};

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("challenge", () => {
  it("names a leader only when both sides have enough trades", () => {
    expect(leaderText(board)).toBe("You lead by 0.35R per trade");
    expect(leaderText({ ...board, leader: "app" })).toBe("The app leads by 0.35R per trade");
    expect(leaderText({ ...board, leader: "tie" })).toBe("A tie so far");
    expect(leaderText({ ...board, leader: "too early", you: { ...board.you, trades: 3 } })).toContain("you have 3");
  });

  it("shows both sides and the duels, and can show only the lost ones", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(JSON.stringify(board), { status: 200, headers: { "content-type": "application/json" } })),
    );
    render(<Challenge />);
    expect((await screen.findByTestId("challenge-score")).textContent).toContain("+6.60");
    expect(screen.getByText(/2 of your trades had no planned stop/)).toBeTruthy();
    const rows = () => screen.getByTestId("challenge-duels").querySelectorAll("tbody tr");
    expect(rows()).toHaveLength(2);
    fireEvent.click(screen.getByLabelText(/Only the ones I lost/));
    expect(rows()).toHaveLength(1);
    expect(rows()[0]!.textContent).toContain("You were on the right side but lost");
  });
});
