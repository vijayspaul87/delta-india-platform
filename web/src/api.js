// Typed client for the control API (same origin, cookies only: no tokens in JS storage).
//
// - Every change carries an Idempotency-Key. If the API answers 403 step_up_required, the
//   registered step-up handler asks for a code or passkey and the request is retried with the
//   SAME key, so an order can never be placed twice by the retry.
// - A 401 triggers one refresh (rotating refresh cookie) and a retry; if that fails the app
//   is told to show the login screen.
export class ApiError extends Error {
    status;
    code;
    body;
    constructor(status, code, message, body) {
        super(message);
        this.status = status;
        this.code = code;
        this.body = body;
    }
}
let stepUpHandler = null;
let authLostHandler = null;
let refreshing = null;
export function setStepUpHandler(h) {
    stepUpHandler = h;
}
export function setAuthLostHandler(h) {
    authLostHandler = h;
}
export function newKey() {
    const c = globalThis.crypto;
    if (typeof c.randomUUID === "function")
        return c.randomUUID();
    const b = new Uint8Array(16); // randomUUID needs a secure context (https or localhost)
    c.getRandomValues(b);
    return Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
}
/** Normalise the API's error shapes into (code, message). HTTPException bodies are
 * {"detail": {"error", "detail"}}; validation errors are {"error", "detail": [...]}. */
export function parseError(status, body) {
    const top = (body && typeof body === "object" ? body : {});
    const inner = top.detail && typeof top.detail === "object" && !Array.isArray(top.detail)
        ? top.detail
        : top;
    const code = typeof inner.error === "string" ? inner.error : undefined;
    const d = inner.detail;
    let message;
    if (Array.isArray(d)) {
        message = d
            .map((e) => {
            const o = (e ?? {});
            const loc = Array.isArray(o.loc) ? o.loc.filter((x) => x !== "body").join(".") : "";
            return loc ? `${loc}: ${String(o.msg)}` : String(o.msg ?? e);
        })
            .join("; ");
    }
    else if (typeof d === "string") {
        message = d;
    }
    else if (d && typeof d === "object") {
        message = JSON.stringify(d);
    }
    else {
        message = code ?? `HTTP ${status}`;
    }
    if (code && message !== code && !message.startsWith(code))
        message = `${code}: ${message}`;
    return { code, message };
}
const NO_REFRESH = ["/auth/refresh", "/auth/login/totp", "/auth/passkey/login/"];
async function refresh() {
    refreshing ??= fetch("/auth/refresh", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Idempotency-Key": newKey() },
    })
        .then((r) => r.ok)
        .catch(() => false)
        .finally(() => {
        refreshing = null;
    });
    return refreshing;
}
export async function request(method, path, body, opts = {}) {
    const key = method === "GET" ? undefined : (opts.idempotencyKey ?? newKey());
    let refreshed = false;
    let stepUps = 0;
    for (;;) {
        const headers = { Accept: "application/json" };
        if (body !== undefined)
            headers["Content-Type"] = "application/json";
        if (key)
            headers["Idempotency-Key"] = key;
        const r = await fetch(path, {
            method,
            headers,
            credentials: "same-origin",
            body: body === undefined ? undefined : JSON.stringify(body),
            signal: opts.signal,
        });
        if (r.ok) {
            if (r.status === 204)
                return undefined;
            const ct = r.headers.get("content-type") ?? "";
            return (ct.includes("json") ? await r.json() : await r.text());
        }
        const data = await r.json().catch(() => ({}));
        const { code, message } = parseError(r.status, data);
        if (r.status === 401 && !refreshed && !NO_REFRESH.some((p) => path.startsWith(p))) {
            refreshed = true;
            if (await refresh())
                continue;
            authLostHandler?.();
        }
        if (r.status === 403 && code === "step_up_required" && !opts.noStepUp && stepUpHandler) {
            if (stepUps < 2) {
                stepUps += 1;
                if (await stepUpHandler(message))
                    continue; // same Idempotency-Key
                throw new ApiError(403, "step_up_cancelled", "Step-up cancelled: nothing was sent", data);
            }
        }
        throw new ApiError(r.status, code, message, data);
    }
}
export const get = (path, opts) => request("GET", path, undefined, opts);
export const post = (path, body, opts) => request("POST", path, body, opts);
export const put = (path, body, opts) => request("PUT", path, body, opts);
export const patch = (path, body, opts) => request("PATCH", path, body, opts);
export const del = (path, body, opts) => request("DELETE", path, body, opts);
export function qs(params) {
    const u = new URLSearchParams();
    for (const [k, v] of Object.entries(params)) {
        if (v !== undefined && v !== null && v !== "")
            u.set(k, String(v));
    }
    const s = u.toString();
    return s ? `?${s}` : "";
}
