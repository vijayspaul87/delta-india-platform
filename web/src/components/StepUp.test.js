import { jsx as _jsx } from "react/jsx-runtime";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { request } from "../api";
import { StepUpDialog } from "./StepUp";
afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
});
describe("StepUpDialog", () => {
    it("asks for a code, calls /auth/step-up, and the order is retried with the same key", async () => {
        const calls = [];
        const replies = [
            { status: 403, body: { detail: { error: "step_up_required", detail: "an order of 4900 USD notional needs a check" } } },
            { status: 200, body: { stepped_up_min: 5 } },
            { status: 201, body: { status: "done" } },
        ];
        vi.stubGlobal("fetch", vi.fn(async (url, init) => {
            const h = init.headers;
            calls.push({ url, key: h["Idempotency-Key"], body: init.body });
            const r = replies.shift();
            return new Response(JSON.stringify(r.body), { status: r.status, headers: { "content-type": "application/json" } });
        }));
        render(_jsx(StepUpDialog, {}));
        let result;
        const p = request("POST", "/orders", { size: 100 }).then((r) => (result = r));
        await screen.findByText(/4900 USD notional/);
        fireEvent.change(screen.getByLabelText(/Authenticator code/), { target: { value: "123456" } });
        await act(async () => {
            fireEvent.click(screen.getByText("Confirm with code"));
        });
        await p;
        expect(result).toEqual({ status: "done" });
        expect(calls.map((c) => c.url)).toEqual(["/orders", "/auth/step-up", "/orders"]);
        expect(calls[1].body).toBe('{"code":"123456"}');
        expect(calls[0].key).toBeTruthy();
        expect(calls[2].key).toBe(calls[0].key);
        expect(screen.queryByText(/4900 USD notional/)).toBeNull();
    });
    it("cancel rejects the request without retrying", async () => {
        const fetchMock = vi.fn(async () => new Response(JSON.stringify({ detail: { error: "step_up_required", detail: "changing leverage" } }), {
            status: 403,
            headers: { "content-type": "application/json" },
        }));
        vi.stubGlobal("fetch", fetchMock);
        render(_jsx(StepUpDialog, {}));
        const p = request("POST", "/leverage", { leverage: "5" });
        const err = p.catch((e) => e);
        await screen.findByText(/changing leverage/);
        await act(async () => {
            fireEvent.click(screen.getByText("Cancel"));
        });
        expect(await err).toMatchObject({ code: "step_up_cancelled" });
        expect(fetchMock).toHaveBeenCalledTimes(1);
    });
});
