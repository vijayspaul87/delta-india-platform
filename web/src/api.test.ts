import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, parseError, qs, request, setAuthLostHandler, setStepUpHandler } from "./api";

type Call = { url: string; init: RequestInit };

function mockFetch(responses: Array<{ status: number; body?: unknown }>) {
  const calls: Call[] = [];
  const fn = vi.fn(async (url: string, init: RequestInit) => {
    calls.push({ url, init });
    const r = responses.shift();
    if (!r) throw new Error(`unexpected fetch ${url}`);
    return new Response(r.body === undefined ? null : JSON.stringify(r.body), {
      status: r.status,
      headers: { "content-type": "application/json" },
    });
  });
  vi.stubGlobal("fetch", fn);
  return calls;
}

const header = (c: Call, k: string) => (c.init.headers as Record<string, string>)[k];
const stepUp = { detail: { error: "step_up_required", detail: "an order of 4900 USD notional needs a fresh check" } };

afterEach(() => {
  vi.unstubAllGlobals();
  setStepUpHandler(null);
  setAuthLostHandler(null);
});

describe("request", () => {
  it("sends an Idempotency-Key on changes only", async () => {
    const calls = mockFetch([{ status: 200, body: { a: 1 } }, { status: 200, body: { ok: true } }]);
    expect(await request("GET", "/positions")).toEqual({ a: 1 });
    await request("POST", "/orders", { size: 1 });
    expect(header(calls[0]!, "Idempotency-Key")).toBeUndefined();
    expect(header(calls[1]!, "Idempotency-Key")).toMatch(/[0-9a-f-]{32,36}/);
    expect(calls[1]!.init.credentials).toBe("same-origin");
    expect(calls[1]!.init.body).toBe('{"size":1}');
  });

  it("retries after a step-up with the SAME Idempotency-Key", async () => {
    const calls = mockFetch([{ status: 403, body: stepUp }, { status: 201, body: { status: "done" } }]);
    const handler = vi.fn(async () => true);
    setStepUpHandler(handler);
    const r = await request("POST", "/orders", { size: 100 }, { idempotencyKey: "fixed-key" });
    expect(r).toEqual({ status: "done" });
    expect(handler).toHaveBeenCalledWith(expect.stringContaining("4900 USD"));
    expect(calls).toHaveLength(2);
    expect(header(calls[0]!, "Idempotency-Key")).toBe("fixed-key");
    expect(header(calls[1]!, "Idempotency-Key")).toBe("fixed-key");
  });

  it("keeps the generated key across the retry too", async () => {
    const calls = mockFetch([{ status: 403, body: stepUp }, { status: 201, body: {} }]);
    setStepUpHandler(async () => true);
    await request("POST", "/leverage", { leverage: "5" });
    expect(header(calls[0]!, "Idempotency-Key")).toBe(header(calls[1]!, "Idempotency-Key"));
  });

  it("does not send anything when the step-up is cancelled", async () => {
    const calls = mockFetch([{ status: 403, body: stepUp }]);
    setStepUpHandler(async () => false);
    await expect(request("POST", "/orders", {})).rejects.toMatchObject({ code: "step_up_cancelled" });
    expect(calls).toHaveLength(1);
  });

  it("noStepUp throws instead of prompting", async () => {
    mockFetch([{ status: 403, body: stepUp }]);
    const handler = vi.fn(async () => true);
    setStepUpHandler(handler);
    await expect(request("POST", "/x", {}, { noStepUp: true })).rejects.toBeInstanceOf(ApiError);
    expect(handler).not.toHaveBeenCalled();
  });

  const no = { status: 401, body: { detail: { error: "not_authenticated" } } };

  it("renews the login once on 401 and retries", async () => {
    const calls = mockFetch([no, no, { status: 200, body: {} }, { status: 200, body: { a: 1 } }]);
    expect(await request("GET", "/positions")).toEqual({ a: 1 });
    expect(calls.map((c) => c.url)).toEqual(["/positions", "/auth/me", "/auth/refresh", "/positions"]);
  });

  it("does not renew again what another tab just renewed", async () => {
    const calls = mockFetch([no, { status: 200, body: {} }, { status: 200, body: { a: 1 } }]);
    expect(await request("GET", "/positions")).toEqual({ a: 1 });
    expect(calls.map((c) => c.url)).toEqual(["/positions", "/auth/me", "/positions"]);
  });

  it("shows the login only when the server says the login is over", async () => {
    mockFetch([no, no, { status: 401, body: { detail: { error: "refresh_failed" } } }]);
    const lost = vi.fn();
    setAuthLostHandler(lost);
    await expect(request("GET", "/positions")).rejects.toMatchObject({ status: 401 });
    expect(lost).toHaveBeenCalledTimes(1);
  });

  it("a server that does not answer is not a logout", async () => {
    const lost = vi.fn();
    setAuthLostHandler(lost);
    mockFetch([no, no, { status: 502 }]); // restarting
    await expect(request("GET", "/positions")).rejects.toMatchObject({ status: 503, code: "offline" });
    mockFetch([no]); // then no connection at all (the next fetch throws)
    await expect(request("GET", "/positions")).rejects.toMatchObject({ code: "offline" });
    expect(lost).not.toHaveBeenCalled();
  });

  it("does not try to refresh a failed login", async () => {
    const calls = mockFetch([{ status: 401, body: { detail: { error: "invalid_credentials" } } }]);
    await expect(request("POST", "/auth/login/totp", {})).rejects.toMatchObject({ code: "invalid_credentials" });
    expect(calls).toHaveLength(1);
  });
});

describe("parseError", () => {
  it("reads HTTPException bodies", () => {
    expect(parseError(422, { detail: { error: "unknown_symbol", detail: "NOPE" } })).toEqual({
      code: "unknown_symbol",
      message: "unknown_symbol: NOPE",
    });
  });
  it("reads validation errors", () => {
    const e = parseError(422, { error: "invalid_request", detail: [{ loc: ["body", "size"], msg: "must be > 0" }] });
    expect(e.code).toBe("invalid_request");
    expect(e.message).toBe("invalid_request: size: must be > 0");
  });
  it("falls back to the status", () => {
    expect(parseError(500, null)).toEqual({ code: undefined, message: "HTTP 500" });
  });
});

describe("qs", () => {
  it("skips empty values", () => {
    expect(qs({ a: "x y", b: "", c: undefined, d: 0, e: false })).toBe("?a=x+y&d=0&e=false");
    expect(qs({})).toBe("");
  });
});
