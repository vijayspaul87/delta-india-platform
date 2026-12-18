import { describe, expect, it } from "vitest";
import { PHASE_LABEL, gradeKind, plainLines, tagLabel } from "./components/TradeAnalysis";

describe("trade analysis helpers", () => {
  it("colours grades and labels phases and tags", () => {
    expect(["A", "B", "C", "D"].map((g) => gradeKind(g as "A"))).toEqual(["ok", "info", "important", "critical"]);
    expect(PHASE_LABEL.open).toBe("At entry");
    expect(PHASE_LABEL.close).toBe("At exit");
    expect(tagLabel("stop_too_tight")).toBe("stop too tight");
  });

  it("turns short markdown into plain lines", () => {
    expect(plainLines("**Bias:** up\n\n- with the trend\n- stop 0.6 ATR  ")).toEqual([
      "Bias: up",
      "- with the trend",
      "- stop 0.6 ATR",
    ]);
  });
});
