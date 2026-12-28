"""/auth: TOTP and passkey login, refresh, logout, step-up, passkey management."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from api.auth import AuthError, IssuedSession, User, new_token
from api.deps import (
    DEVICE_COOKIE,
    REFRESH_COOKIE,
    SESSION_COOKIE,
    AppState,
    Ctx,
    client_ip,
    ctx,
    state,
)
from engine.common.trading.audit import audit
from engine.common.trading.streams import ALERTS

router = APIRouter(prefix="/auth", tags=["auth"])


class TotpLogin(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    code: str = Field(min_length=6, max_length=8)


class TotpCode(BaseModel):
    code: str = Field(min_length=6, max_length=8)


class PasskeyBegin(BaseModel):
    username: str | None = None


class PasskeyFinish(BaseModel):
    challenge_id: str
    credential: dict[str, Any]
    name: str | None = None


def _check_origin(request: Request, st: AppState) -> None:
    origin = request.headers.get("origin")
    if origin is not None and origin != st.settings.api_origin:
        raise HTTPException(403, {"error": "bad_origin"})


async def _throttle_check(st: AppState, username: str, ip: str) -> None:
    r, p = st.bus.redis, st.bus.prefix
    for k in (f"lf:u:{username}", f"lf:ip:{ip}"):
        n = await r.get(p + k)
        if n is not None and int(n) >= st.settings.api_login_max_failures:
            raise HTTPException(
                429,
                {"error": "too_many_failures", "detail": "too many failed logins; wait 15 minutes"},
            )


async def _throttle_fail(st: AppState, username: str, ip: str) -> None:
    r, p = st.bus.redis, st.bus.prefix
    for k in (f"lf:u:{username}", f"lf:ip:{ip}"):
        n = await r.incr(p + k)
        if n == 1:
            await r.expire(p + k, 900)


async def _throttle_clear(st: AppState, username: str) -> None:
    await st.bus.redis.delete(st.bus.prefix + f"lf:u:{username}")


def _set_cookies(resp: Response, st: AppState, issued: tuple[str, str] | None) -> None:
    secure = st.settings.api_cookie_secure
    if issued is None:
        resp.delete_cookie(SESSION_COOKIE, path="/")
        resp.delete_cookie(REFRESH_COOKIE, path="/auth/refresh")
        return
    token, refresh = issued
    resp.set_cookie(
        SESSION_COOKIE,
        token,
        httponly=True,
        secure=secure,
        samesite="strict",
        path="/",
        max_age=st.settings.api_session_max_h * 3600,
    )
    resp.set_cookie(
        REFRESH_COOKIE,
        refresh,
        httponly=True,
        secure=secure,
        samesite="strict",
        path="/auth/refresh",
        max_age=st.settings.api_refresh_days * 86400,
    )


async def _login(
    request: Request, resp: Response, st: AppState, user: User, method: str
) -> dict[str, Any]:
    ip = client_ip(request, st.settings)
    did = request.cookies.get(DEVICE_COOKIE) or new_token()
    ua = request.headers.get("user-agent", "")
    try:
        device_id, is_new = await st.auth.device(user, did, ua, ip)
        issued: IssuedSession = await st.auth.issue_session(
            user, method=method, device_id=device_id, new_device=is_new, ip=ip
        )
    except AuthError as e:
        raise HTTPException(403, {"error": "login_refused", "detail": str(e)}) from None
    resp.set_cookie(
        DEVICE_COOKIE,
        did,
        httponly=True,
        secure=st.settings.api_cookie_secure,
        samesite="strict",
        path="/",
        max_age=400 * 86400,
    )
    _set_cookies(resp, st, (issued.session_token, issued.refresh_token))
    await _throttle_clear(st, user.username)
    await audit(
        st.pool,
        f"user:{user.username}",
        "auth.login",
        None,
        details={
            "method": method,
            "ip": ip,
            "device_id": device_id,
            "new_device": is_new,
            "user_agent": ua[:200],
        },
    )
    if is_new:
        await st.bus.publish_json(
            ALERTS,
            "auth.new_device",
            {
                "severity": "critical",
                "user": user.username,
                "ip": ip,
                "user_agent": ua[:120],
            },
        )
    return {
        "user": user.username,
        "method": method,
        "new_device": is_new,
        "session_idle_min": st.settings.api_session_idle_min,
    }


@router.post("/login/totp")
async def login_totp(
    body: TotpLogin,
    request: Request,
    resp: Response,
    st: AppState = Depends(state),  # noqa: B008
) -> dict[str, Any]:
    _check_origin(request, st)
    ip = client_ip(request, st.settings)
    await _throttle_check(st, body.username, ip)
    user = await st.auth.get_user(body.username)
    if user is None or user.disabled or not await st.auth.verify_totp(user, body.code):
        await _throttle_fail(st, body.username, ip)
        await audit(
            st.pool,
            f"user:{body.username}",
            "auth.login_failed",
            None,
            details={"method": "totp", "ip": ip},
        )
        raise HTTPException(401, {"error": "invalid_credentials"})
    return await _login(request, resp, st, user, "totp")


@router.post("/passkey/login/begin")
async def passkey_login_begin(
    body: PasskeyBegin,
    request: Request,
    st: AppState = Depends(state),  # noqa: B008
) -> dict[str, Any]:
    _check_origin(request, st)
    return await st.auth.passkey_login_begin(body.username)


@router.post("/passkey/login/finish")
async def passkey_login_finish(
    body: PasskeyFinish,
    request: Request,
    resp: Response,
    st: AppState = Depends(state),  # noqa: B008
) -> dict[str, Any]:
    _check_origin(request, st)
    ip = client_ip(request, st.settings)
    await _throttle_check(st, "passkey", ip)
    try:
        user = await st.auth.passkey_verify(body.challenge_id, body.credential)
    except AuthError as e:
        await _throttle_fail(st, "passkey", ip)
        await audit(
            st.pool,
            "user:?",
            "auth.login_failed",
            None,
            details={"method": "passkey", "ip": ip, "error": str(e)},
        )
        raise HTTPException(401, {"error": "invalid_credentials"}) from None
    return await _login(request, resp, st, user, "passkey")


@router.post("/refresh")
async def refresh(
    request: Request,
    resp: Response,
    st: AppState = Depends(state),  # noqa: B008
) -> dict[str, Any]:
    _check_origin(request, st)
    rt = request.cookies.get(REFRESH_COOKIE)
    rotated = await st.auth.refresh(rt)
    if rotated is None:
        if ended := await st.auth.ended_why(rt):
            await audit(
                st.pool,
                f"user:{ended[0]}",
                "auth.login_ended",
                None,
                details={
                    "why": ended[1],
                    "ip": client_ip(request, st.settings),
                    "user_agent": request.headers.get("user-agent", "")[:200],
                },
            )
        _set_cookies(resp, st, None)
        raise HTTPException(401, {"error": "refresh_failed"})
    _set_cookies(resp, st, rotated)
    return {"ok": True}


@router.post("/logout")
async def logout(resp: Response, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    await c.st.auth.revoke(c.session.id)
    await c.audit("auth.logout")
    _set_cookies(resp, c.st, None)
    return {"ok": True}


@router.get("/me")
async def me(c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    s = c.session
    return {
        "user": s.user.username,
        "method": s.auth_method,
        "created_at": s.created_at,
        "stepped_up": s.stepped_up(c.st.settings.api_stepup_min),
        "passkeys": len(await c.st.auth.list_passkeys(s.user)),
    }


@router.post("/step-up")
async def step_up_totp(body: TotpCode, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    # a wrong code counts against the user (5 per 15 minutes, as at login): a stolen session
    # must not be able to guess its way to the riskier actions
    r, key = c.st.bus.redis, f"{c.st.bus.prefix}su:u:{c.session.user.username}"
    if int(await r.get(key) or 0) >= c.st.settings.api_login_max_failures:
        raise HTTPException(
            429, {"error": "too_many_failures", "detail": "too many wrong codes; wait 15 minutes"}
        )
    if not await c.st.auth.verify_totp(c.session.user, body.code):
        if await r.incr(key) == 1:
            await r.expire(key, 900)
        await c.audit("auth.stepup_failed", method="totp")
        raise HTTPException(401, {"error": "invalid_code"})
    await r.delete(key)
    await c.st.auth.mark_stepup(c.session)
    await c.audit("auth.stepup", method="totp")
    return {"stepped_up_min": c.st.settings.api_stepup_min}


@router.post("/step-up/passkey/begin")
async def step_up_passkey_begin(c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    try:
        return await c.st.auth.passkey_stepup_begin(c.session.user)
    except AuthError as e:
        raise HTTPException(400, {"error": str(e)}) from None


@router.post("/step-up/passkey/finish")
async def step_up_passkey_finish(
    body: PasskeyFinish,
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, Any]:
    try:
        user = await c.st.auth.passkey_verify(body.challenge_id, body.credential, "stepup")
    except AuthError as e:
        await c.audit("auth.stepup_failed", method="passkey")
        raise HTTPException(401, {"error": str(e)}) from None
    if user.id != c.session.user.id:
        raise HTTPException(403, {"error": "passkey belongs to another user"})
    await c.st.auth.mark_stepup(c.session)
    await c.audit("auth.stepup", method="passkey")
    return {"stepped_up_min": c.st.settings.api_stepup_min}


@router.get("/passkeys")
async def passkeys(c: Ctx = Depends(ctx)) -> list[dict[str, Any]]:  # noqa: B008
    return await c.st.auth.list_passkeys(c.session.user)


@router.post("/passkeys/register/begin")
async def passkey_register_begin(c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    c.require_stepup("adding a passkey")
    return await c.st.auth.passkey_register_begin(c.session.user)


@router.post("/passkeys/register/finish")
async def passkey_register_finish(
    body: PasskeyFinish,
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, Any]:
    c.require_stepup("adding a passkey")
    try:
        cred = await c.st.auth.passkey_register_finish(
            c.session.user, body.challenge_id, body.credential, body.name
        )
    except AuthError as e:
        raise HTTPException(400, {"error": str(e)}) from None
    await c.audit("auth.passkey_added", cred, name=body.name)
    await c.st.bus.publish_json(
        ALERTS,
        "auth.passkey_added",
        {
            "severity": "important",
            "user": c.session.user.username,
            "ip": c.ip,
        },
    )
    return {"credential_id": cred}


@router.delete("/passkeys/{credential_id}")
async def passkey_delete(credential_id: str, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    c.require_stepup("removing a passkey")
    if not await c.st.auth.delete_passkey(c.session.user, credential_id):
        raise HTTPException(404, {"error": "unknown_passkey"})
    await c.audit("auth.passkey_removed", credential_id)
    await c.st.bus.publish_json(
        ALERTS,
        "auth.passkey_removed",
        {"severity": "important", "user": c.session.user.username, "ip": c.ip},
    )
    return {"removed": True}


@router.get("/devices")
async def devices(c: Ctx = Depends(ctx)) -> list[dict[str, Any]]:  # noqa: B008
    rows = await c.st.auth.list_devices(c.session.user)
    return [r | {"current": r["id"] == c.session.device_id} for r in rows]


@router.delete("/devices/{device_id}")
async def device_revoke(device_id: int, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """Revoking only removes access, so it needs no step-up (like the kill switch). The device
    cannot log in again until re-enabled from the server shell."""
    if not await c.st.auth.revoke_device(c.session.user, device_id):
        raise HTTPException(404, {"error": "unknown_device"})
    await c.audit("auth.device_revoked", str(device_id))
    await c.st.bus.publish_json(
        ALERTS,
        "auth.device_revoked",
        {"severity": "important", "user": c.session.user.username, "device": device_id},
    )
    return {"revoked": True, "current": device_id == c.session.device_id}


@router.get("/sessions")
async def sessions(c: Ctx = Depends(ctx)) -> list[dict[str, Any]]:  # noqa: B008
    rows = await c.st.auth.list_sessions(c.session.user)
    return [r | {"current": c.session.id.startswith(r["id"])} for r in rows]


@router.delete("/sessions/{session_id}")
async def session_revoke(session_id: str, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    if not await c.st.auth.revoke_session_prefix(c.session.user, session_id):
        raise HTTPException(404, {"error": "unknown_session"})
    await c.audit("auth.session_revoked", session_id)
    return {"revoked": True, "current": c.session.id.startswith(session_id)}
