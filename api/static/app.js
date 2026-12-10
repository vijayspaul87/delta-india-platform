"use strict";
// Minimal client for /auth: TOTP login, passkey login and registration, kill switch.
const $ = (id) => document.getElementById(id);
const out = (x) => { $("out").textContent = typeof x === "string" ? x : JSON.stringify(x, null, 2); };
const b64u = {
  toBuf: (s) => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/").padEnd(Math.ceil(s.length / 4) * 4, "=")), (c) => c.charCodeAt(0)).buffer,
  fromBuf: (b) => btoa(String.fromCharCode(...new Uint8Array(b))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, ""),
};

async function api(method, path, body) {
  const headers = { "Content-Type": "application/json" };
  if (method !== "GET") headers["Idempotency-Key"] = crypto.randomUUID();
  const r = await fetch(path, { method, headers, credentials: "same-origin",
    body: body === undefined ? undefined : JSON.stringify(body) });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(r.status), { data });
  return data;
}

function credToJSON(c) {
  const r = c.response, j = { id: c.id, rawId: b64u.fromBuf(c.rawId), type: c.type,
    clientExtensionResults: c.getClientExtensionResults(), response: {} };
  for (const k of ["clientDataJSON", "attestationObject", "authenticatorData", "signature", "userHandle"]) {
    if (r[k]) j.response[k] = b64u.fromBuf(r[k]);
  }
  if (r.getTransports) j.response.transports = r.getTransports();
  return j;
}

function prepGet(o) {
  o.challenge = b64u.toBuf(o.challenge);
  (o.allowCredentials || []).forEach((c) => { c.id = b64u.toBuf(c.id); });
  return o;
}

function prepCreate(o) {
  o.challenge = b64u.toBuf(o.challenge);
  o.user.id = b64u.toBuf(o.user.id);
  (o.excludeCredentials || []).forEach((c) => { c.id = b64u.toBuf(c.id); });
  return o;
}

async function refreshView() {
  try {
    const me = await api("GET", "/auth/me");
    $("who").textContent = me.user;
    $("session").textContent = `method ${me.method}, passkeys ${me.passkeys}`;
    $("signed-in").hidden = false; $("signed-out").hidden = true;
  } catch { $("signed-in").hidden = true; $("signed-out").hidden = false; }
}

const run = (fn) => async () => { try { out(await fn()); } catch (e) { out(e.data || String(e)); } await refreshView(); };

$("login-totp").onclick = run(() => api("POST", "/auth/login/totp",
  { username: $("username").value, code: $("code").value }));

$("login-passkey").onclick = run(async () => {
  const b = await api("POST", "/auth/passkey/login/begin", { username: $("username").value || null });
  const c = await navigator.credentials.get({ publicKey: prepGet(b.options) });
  return api("POST", "/auth/passkey/login/finish", { challenge_id: b.challenge_id, credential: credToJSON(c) });
});

$("add-passkey").onclick = run(async () => {
  if ($("stepup-code").value) await api("POST", "/auth/step-up", { code: $("stepup-code").value });
  const b = await api("POST", "/auth/passkeys/register/begin");
  const c = await navigator.credentials.create({ publicKey: prepCreate(b.options) });
  return api("POST", "/auth/passkeys/register/finish",
    { challenge_id: b.challenge_id, credential: credToJSON(c), name: $("pk-name").value || null });
});

$("kill").onclick = run(() => confirm("Cancel all orders and close all positions?")
  ? api("POST", "/kill-switch", { active: true, reason: "kill from /ui" }) : "cancelled");

$("push-on").onclick = run(async () => {
  if (!("serviceWorker" in navigator) || !("PushManager" in window)) return "Web Push not supported here (on iPhone: add this page to the Home Screen first)";
  if (await Notification.requestPermission() !== "granted") return "notifications not allowed";
  const { key } = await api("GET", "/push/vapid-public-key");
  const reg = await navigator.serviceWorker.register("/ui/sw.js", { scope: "/ui" });
  await navigator.serviceWorker.ready;
  const sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64u.toBuf(key) });
  return api("POST", "/push/subscribe", sub.toJSON());
});

$("push-test").onclick = run(() => api("POST", "/push/test", { severity: $("test-sev").value }));

$("logout").onclick = run(() => api("POST", "/auth/logout"));
refreshView();
