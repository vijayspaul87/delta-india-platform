// Passkeys (WebAuthn): login, step-up, registration. The API sends py_webauthn options as
// JSON with base64url fields; the browser needs ArrayBuffers, and the API wants JSON back.
import { post } from "./api";

export const b64u = {
  toBuf(s: string): ArrayBuffer {
    const b64 = s.replace(/-/g, "+").replace(/_/g, "/").padEnd(Math.ceil(s.length / 4) * 4, "=");
    return Uint8Array.from(atob(b64), (c) => c.charCodeAt(0)).buffer;
  },
  fromBuf(b: ArrayBuffer | ArrayBufferView): string {
    const bytes =
      b instanceof ArrayBuffer ? new Uint8Array(b) : new Uint8Array(b.buffer, b.byteOffset, b.byteLength);
    let s = "";
    for (const x of bytes) s += String.fromCharCode(x);
    return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  },
};

type Opts = Record<string, unknown> & { challenge: string };

interface CredLike {
  id: string;
  rawId: ArrayBuffer;
  type: string;
  response: Record<string, unknown> & { getTransports?: () => string[] };
  getClientExtensionResults(): unknown;
}

export function credentialToJSON(c: CredLike): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  const r = c.response;
  for (const k of ["clientDataJSON", "attestationObject", "authenticatorData", "signature", "userHandle"]) {
    const v = r[k];
    if (v instanceof ArrayBuffer || ArrayBuffer.isView(v)) out[k] = b64u.fromBuf(v as ArrayBuffer);
  }
  if (typeof r.getTransports === "function") out.transports = r.getTransports();
  return {
    id: c.id,
    rawId: b64u.fromBuf(c.rawId),
    type: c.type,
    clientExtensionResults: c.getClientExtensionResults(),
    response: out,
  };
}

export function requestOptions(o: Opts): PublicKeyCredentialRequestOptions {
  const allow = (o.allowCredentials as { id: string; type: string; transports?: string[] }[]) ?? [];
  return {
    ...(o as object),
    challenge: b64u.toBuf(o.challenge),
    allowCredentials: allow.map((c) => ({ ...c, id: b64u.toBuf(c.id) })),
  } as PublicKeyCredentialRequestOptions;
}

export function creationOptions(o: Opts): PublicKeyCredentialCreationOptions {
  const user = o.user as { id: string; name: string; displayName: string };
  const exclude = (o.excludeCredentials as { id: string; type: string }[]) ?? [];
  return {
    ...(o as object),
    challenge: b64u.toBuf(o.challenge),
    user: { ...user, id: b64u.toBuf(user.id) },
    excludeCredentials: exclude.map((c) => ({ ...c, id: b64u.toBuf(c.id) })),
  } as PublicKeyCredentialCreationOptions;
}

export const passkeysSupported = (): boolean =>
  typeof window !== "undefined" && "PublicKeyCredential" in window && !!navigator.credentials;

interface Begin {
  challenge_id: string;
  options: Opts;
}

async function getAssertion(b: Begin): Promise<Record<string, unknown>> {
  const c = await navigator.credentials.get({ publicKey: requestOptions(b.options) });
  if (!c) throw new Error("no passkey selected");
  return credentialToJSON(c as unknown as CredLike);
}

export async function passkeyLogin(username?: string): Promise<unknown> {
  const b = await post<Begin>("/auth/passkey/login/begin", { username: username || null });
  return post("/auth/passkey/login/finish", { challenge_id: b.challenge_id, credential: await getAssertion(b) });
}

export async function passkeyStepUp(): Promise<unknown> {
  const b = await post<Begin>("/auth/step-up/passkey/begin", undefined, { noStepUp: true });
  return post(
    "/auth/step-up/passkey/finish",
    { challenge_id: b.challenge_id, credential: await getAssertion(b) },
    { noStepUp: true },
  );
}

export async function passkeyRegister(name: string): Promise<unknown> {
  const b = await post<Begin>("/auth/passkeys/register/begin");
  const c = await navigator.credentials.create({ publicKey: creationOptions(b.options) });
  if (!c) throw new Error("passkey creation cancelled");
  return post("/auth/passkeys/register/finish", {
    challenge_id: b.challenge_id,
    credential: credentialToJSON(c as unknown as CredLike),
    name: name || null,
  });
}
