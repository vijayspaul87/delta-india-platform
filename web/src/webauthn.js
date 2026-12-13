// Passkeys (WebAuthn): login, step-up, registration. The API sends py_webauthn options as
// JSON with base64url fields; the browser needs ArrayBuffers, and the API wants JSON back.
import { post } from "./api";
export const b64u = {
    toBuf(s) {
        const b64 = s.replace(/-/g, "+").replace(/_/g, "/").padEnd(Math.ceil(s.length / 4) * 4, "=");
        return Uint8Array.from(atob(b64), (c) => c.charCodeAt(0)).buffer;
    },
    fromBuf(b) {
        const bytes = b instanceof ArrayBuffer ? new Uint8Array(b) : new Uint8Array(b.buffer, b.byteOffset, b.byteLength);
        let s = "";
        for (const x of bytes)
            s += String.fromCharCode(x);
        return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
    },
};
export function credentialToJSON(c) {
    const out = {};
    const r = c.response;
    for (const k of ["clientDataJSON", "attestationObject", "authenticatorData", "signature", "userHandle"]) {
        const v = r[k];
        if (v instanceof ArrayBuffer || ArrayBuffer.isView(v))
            out[k] = b64u.fromBuf(v);
    }
    if (typeof r.getTransports === "function")
        out.transports = r.getTransports();
    return {
        id: c.id,
        rawId: b64u.fromBuf(c.rawId),
        type: c.type,
        clientExtensionResults: c.getClientExtensionResults(),
        response: out,
    };
}
export function requestOptions(o) {
    const allow = o.allowCredentials ?? [];
    return {
        ...o,
        challenge: b64u.toBuf(o.challenge),
        allowCredentials: allow.map((c) => ({ ...c, id: b64u.toBuf(c.id) })),
    };
}
export function creationOptions(o) {
    const user = o.user;
    const exclude = o.excludeCredentials ?? [];
    return {
        ...o,
        challenge: b64u.toBuf(o.challenge),
        user: { ...user, id: b64u.toBuf(user.id) },
        excludeCredentials: exclude.map((c) => ({ ...c, id: b64u.toBuf(c.id) })),
    };
}
export const passkeysSupported = () => typeof window !== "undefined" && "PublicKeyCredential" in window && !!navigator.credentials;
async function getAssertion(b) {
    const c = await navigator.credentials.get({ publicKey: requestOptions(b.options) });
    if (!c)
        throw new Error("no passkey selected");
    return credentialToJSON(c);
}
export async function passkeyLogin(username) {
    const b = await post("/auth/passkey/login/begin", { username: username || null });
    return post("/auth/passkey/login/finish", { challenge_id: b.challenge_id, credential: await getAssertion(b) });
}
export async function passkeyStepUp() {
    const b = await post("/auth/step-up/passkey/begin", undefined, { noStepUp: true });
    return post("/auth/step-up/passkey/finish", { challenge_id: b.challenge_id, credential: await getAssertion(b) }, { noStepUp: true });
}
export async function passkeyRegister(name) {
    const b = await post("/auth/passkeys/register/begin");
    const c = await navigator.credentials.create({ publicKey: creationOptions(b.options) });
    if (!c)
        throw new Error("passkey creation cancelled");
    return post("/auth/passkeys/register/finish", {
        challenge_id: b.challenge_id,
        credential: credentialToJSON(c),
        name: name || null,
    });
}
