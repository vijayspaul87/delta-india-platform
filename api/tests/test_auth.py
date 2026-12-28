"""Auth: TOTP login, throttling, sessions, refresh rotation, step-up, passkeys, CSRF."""

from datetime import UTC, datetime, timedelta

import pyotp

from api.tests.conftest import ORIGIN
from api.tests.softauthn import SoftAuthenticator


async def test_unauthenticated_is_401(api):
    assert (await api.req("GET", "/positions")).status_code == 401
    assert (await api.req("GET", "/health")).json() == {"status": "ok"}


async def test_totp_login_sets_strict_httponly_cookies(api):
    await api.create_user()
    r = await api.login()
    cookies = r.headers.get_list("set-cookie")
    sid = next(c for c in cookies if c.startswith("sid="))
    rt = next(c for c in cookies if c.startswith("rt="))
    for c in (sid, rt):
        assert "HttpOnly" in c and "Secure" in c and "SameSite=strict" in c
    assert "Path=/auth/refresh" in rt
    me = (await api.req("GET", "/auth/me")).json()
    assert me["user"] == "vijay" and me["method"] == "totp"
    acts = [r["action"] for r in await api.pool.fetch("SELECT action FROM audit_log")]
    assert "auth.login" in acts


async def test_bad_code_and_replay_and_throttle(api, bus):
    await api.create_user()
    code = await api.code()
    ok = await api.req("POST", "/auth/login/totp", json={"username": "vijay", "code": code})
    assert ok.status_code == 200
    replay = await api.req("POST", "/auth/login/totp", json={"username": "vijay", "code": code})
    assert replay.status_code == 401  # each TOTP step works once
    for _ in range(4):
        await api.req("POST", "/auth/login/totp", json={"username": "vijay", "code": "000000"})
    r = await api.req(
        "POST", "/auth/login/totp", json={"username": "vijay", "code": await api.code()}
    )
    assert r.status_code == 429  # locked for 15 min after 5 failures


async def test_new_device_alert_once(api, bus):
    await api.create_user()
    await api.login()
    await api.login()  # same device cookie
    alerts = [k for _, k, _ in await bus.read("alerts")]
    assert alerts.count("auth.new_device") == 1


def put_cookie(api, name: str, value: str, path: str) -> None:
    jar = api.c.cookies.jar
    for c in [c for c in jar if c.name == name]:
        jar.clear(c.domain, c.path, c.name)
    api.c.cookies.set(name, value, domain="localhost.local", path=path)


async def test_idle_timeout_and_logout(api):
    await api.create_user()
    await api.login()
    # an hour without use, not less
    await api.pool.execute("UPDATE sessions SET last_seen = now() - interval '58 minutes'")
    assert (await api.req("GET", "/auth/me")).status_code == 200
    await api.pool.execute("UPDATE sessions SET last_seen = now() - interval '61 minutes'")
    assert (await api.req("GET", "/auth/me")).status_code == 401
    await api.login()
    assert (await api.req("POST", "/auth/logout")).status_code == 200
    assert (await api.req("GET", "/auth/me")).status_code == 401


async def test_refresh_rotates_and_reuse_revokes(api):
    await api.create_user()
    await api.login()
    old_rt = api.c.cookies.get("rt", path="/auth/refresh")
    r = await api.req("POST", "/auth/refresh")
    assert r.status_code == 200
    assert (await api.req("GET", "/auth/me")).status_code == 200
    # the new login was used, so replaying the old refresh token (stolen cookie) kills the session
    assert api.c.cookies.get("rt", path="/auth/refresh") != old_rt
    put_cookie(api, "rt", old_rt, "/auth/refresh")
    assert (await api.req("POST", "/auth/refresh")).status_code == 401
    assert (await api.req("GET", "/auth/me")).status_code == 401
    d = await api.pool.fetchval("SELECT details FROM audit_log WHERE action = 'auth.login_ended'")
    assert "an old login key was used again" in str(d)


async def test_a_renewal_whose_answer_was_lost_can_be_tried_again(api):
    """A phone sleeps or loses its signal during a renewal: it still has the old cookies."""
    await api.create_user()
    await api.login()
    first = api.c.cookies.get("rt", path="/auth/refresh")
    sid = api.c.cookies.get("sid", path="/")
    for _ in range(3):  # three answers in a row never arrive
        assert (await api.req("POST", "/auth/refresh")).status_code == 200
        lost = api.c.cookies.get("rt", path="/auth/refresh")
        put_cookie(api, "rt", first, "/auth/refresh")
        put_cookie(api, "sid", sid, "/")
    assert (await api.req("GET", "/auth/me")).status_code == 401  # only the renewal is accepted
    assert (await api.req("POST", "/auth/refresh")).status_code == 200
    assert (await api.req("GET", "/auth/me")).status_code == 200
    # that one arrived and was used: from now on an older token is a stolen one again
    put_cookie(api, "rt", lost, "/auth/refresh")
    assert (await api.req("POST", "/auth/refresh")).status_code == 401
    assert (await api.req("GET", "/auth/me")).status_code == 401


async def test_a_lost_renewal_does_not_outlive_the_limits(api):
    await api.create_user()
    await api.login()
    first = api.c.cookies.get("rt", path="/auth/refresh")
    assert (await api.req("POST", "/auth/refresh")).status_code == 200
    put_cookie(api, "rt", first, "/auth/refresh")
    await api.pool.execute("UPDATE sessions SET created_at = now() - interval '13 hours'")
    assert (await api.req("POST", "/auth/refresh")).status_code == 401


async def test_csrf_guards(api):
    await api.create_user()
    await api.login()
    evil = await api.req(
        "POST", "/kill-switch", json={"active": True}, headers={"origin": "https://evil.example"}
    )
    assert evil.status_code == 403
    no_key = await api.c.post("/kill-switch", json={"active": True}, headers={"origin": ORIGIN})
    assert no_key.status_code == 400 and no_key.json()["detail"]["error"] == (
        "idempotency_key_required"
    )


async def test_passkey_register_needs_stepup_then_login(api):
    await api.create_user()
    await api.login()
    await api.expire_stepup()
    r = await api.req("POST", "/auth/passkeys/register/begin")
    assert r.status_code == 403 and r.json()["detail"]["error"] == "step_up_required"
    await api.step_up()
    begin = (await api.req("POST", "/auth/passkeys/register/begin")).json()
    dev = SoftAuthenticator("localhost", ORIGIN)
    fin = await api.req(
        "POST",
        "/auth/passkeys/register/finish",
        json={
            "challenge_id": begin["challenge_id"],
            "credential": dev.create(begin["options"]),
            "name": "test phone",
        },
    )
    assert fin.status_code == 200, fin.text

    await api.req("POST", "/auth/logout")
    b = (await api.req("POST", "/auth/passkey/login/begin", json={"username": "vijay"})).json()
    r = await api.req(
        "POST",
        "/auth/passkey/login/finish",
        json={"challenge_id": b["challenge_id"], "credential": dev.get(b["options"])},
    )
    assert r.status_code == 200, r.text
    assert (await api.req("GET", "/auth/me")).json()["method"] == "passkey"

    # passkey step-up
    await api.expire_stepup()
    b = (await api.req("POST", "/auth/step-up/passkey/begin")).json()
    r = await api.req(
        "POST",
        "/auth/step-up/passkey/finish",
        json={"challenge_id": b["challenge_id"], "credential": dev.get(b["options"])},
    )
    assert r.status_code == 200
    assert (await api.req("GET", "/auth/me")).json()["stepped_up"] is True


async def test_passkey_rejects_wrong_origin_reused_challenge_and_no_uv(api):
    await api.create_user()
    await api.login()
    begin = (await api.req("POST", "/auth/passkeys/register/begin")).json()
    dev = SoftAuthenticator("localhost", ORIGIN)
    await api.req(
        "POST",
        "/auth/passkeys/register/finish",
        json={"challenge_id": begin["challenge_id"], "credential": dev.create(begin["options"])},
    )
    b = (await api.req("POST", "/auth/passkey/login/begin", json={})).json()
    phish = SoftAuthenticator("localhost", "https://evil.example")
    phish.key, phish.cred_id = dev.key, dev.cred_id
    bad = await api.req(
        "POST",
        "/auth/passkey/login/finish",
        json={"challenge_id": b["challenge_id"], "credential": phish.get(b["options"])},
    )
    assert bad.status_code == 401
    # the challenge was consumed by the failed attempt
    again = await api.req(
        "POST",
        "/auth/passkey/login/finish",
        json={"challenge_id": b["challenge_id"], "credential": dev.get(b["options"])},
    )
    assert again.status_code == 401
    b = (await api.req("POST", "/auth/passkey/login/begin", json={})).json()
    no_uv = await api.req(
        "POST",
        "/auth/passkey/login/finish",
        json={"challenge_id": b["challenge_id"], "credential": dev.get(b["options"], flags=0x01)},
    )
    assert no_uv.status_code == 401


async def test_absolute_session_lifetime(api):
    await api.create_user()
    await api.login()
    await api.pool.execute(
        "UPDATE sessions SET created_at = $1", datetime.now(UTC) - timedelta(hours=13)
    )
    assert (await api.req("GET", "/auth/me")).status_code == 401
    assert pyotp  # imported for clarity of test intent


async def test_step_up_wrong_codes_are_throttled(api):
    """A stolen session cannot guess the code: 5 wrong step-up codes lock it for 15 minutes."""
    await api.create_user()
    await api.login()
    await api.expire_stepup()
    for _ in range(5):
        r = await api.req("POST", "/auth/step-up", json={"code": "000000"})
        assert r.status_code == 401
    r = await api.req("POST", "/auth/step-up", json={"code": "000000"})
    assert r.status_code == 429 and r.json()["detail"]["error"] == "too_many_failures"
