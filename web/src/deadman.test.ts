import { describe, expect, it } from "vitest";
import { deadmanReason, deadmanStatus } from "./deadman";

const now = 1_000_000;

describe("deadmanStatus", () => {
  it("is off when Execution has no health", () => {
    expect(deadmanStatus({}, now).state).toBe("off");
  });
  it("is stale when the report is old", () => {
    expect(
      deadmanStatus(
        { execution: { ts: now - 60, deadman_registered: true } },
        now,
      ).state,
    ).toBe("stale");
  });
  it("is ok when registered", () => {
    const s = deadmanStatus(
      { execution: { ts: now - 2, deadman_registered: true } },
      now,
    );
    expect(s.state).toBe("ok");
    expect(s.label).toBe("Dead-man on");
  });
  it("explains a failure", () => {
    const s = deadmanStatus(
      {
        execution: {
          ts: now - 2,
          deadman_registered: false,
          deadman_error:
            "Delta API error 401 on /v2/heartbeat/create: ip_not_whitelisted_for_api_key",
        },
      },
      now,
    );
    expect(s.state).toBe("failing");
    expect(s.label).toBe(
      "Dead-man failing: IP not whitelisted on the trade key",
    );
    expect(s.detail).toContain("/v2/heartbeat/create");
  });
});

describe("deadmanReason", () => {
  it("maps known Delta errors", () => {
    expect(deadmanReason("Delta API error 401 on /x: Signature Mismatch")).toBe(
      "wrong trade API secret",
    );
    expect(deadmanReason("something else")).toBe("something else");
  });
});
