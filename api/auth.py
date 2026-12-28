"""Authentication for the control API (PLAN.md §6, §8).

- Users are created from the server shell (`python -m api.admin add-user`), never by sign-up.
- Login: TOTP (authenticator app) or passkey (WebAuthn). Passkeys are added from a
  logged-in session after a step-up.
- Sessions: opaque random tokens; only their SHA-256 is stored. Idle timeout (1 h) and
  absolute lifetime (12 h). A separate refresh token (httpOnly cookie scoped to
  /auth/refresh) is rotated on every use; reusing an old refresh token revokes the session
  (unless the newer login was never used: its answer was lost on the way to the device).
- Step-up: a fresh TOTP/passkey check, valid a few minutes, required for sensitive actions.
- Devices: identified by a long-lived random httpOnly cookie; a login from a new device is
  reported as a critical alert.
"""

from __future__ import annotations

import hashlib
import secrets
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import asyncpg
import pyotp
from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from engine.common import jsonx
from engine.common.config import Settings


def new_token() -> str:
    return secrets.token_urlsafe(32)


def sha256(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


class AuthError(Exception):
    """Authentication failed. The message is safe to show to the client."""


@dataclass(frozen=True, slots=True)
class User:
    id: int
    username: str
    has_totp: bool
    disabled: bool


@dataclass(frozen=True, slots=True)
class Session:
    id: str  # hash
    user: User
    device_id: int | None
    created_at: datetime
    last_seen: datetime
    stepup_at: datetime | None
    auth_method: str

    def stepped_up(self, minutes: int, now: datetime | None = None) -> bool:
        now = now or datetime.now(UTC)
        return self.stepup_at is not None and now - self.stepup_at <= timedelta(minutes=minutes)


@dataclass(frozen=True, slots=True)
class IssuedSession:
    session_token: str
    refresh_token: str
    session: Session
    new_device: bool


class AuthStore:
    def __init__(self, pool: asyncpg.Pool, settings: Settings) -> None:
        self.pool = pool
        self.s = settings

    # ------------------------------------------------------------------ users

    async def create_user(self, username: str) -> tuple[User, str]:
        """Create a user with a fresh TOTP secret. Returns (user, secret)."""
        secret = pyotp.random_base32()
        row = await self.pool.fetchrow(
            "INSERT INTO users (username, totp_secret) VALUES ($1, $2)"
            " RETURNING id, username, disabled",
            username,
            secret,
        )
        return User(row["id"], row["username"], True, row["disabled"]), secret

    async def reset_totp(self, username: str) -> str:
        secret = pyotp.random_base32()
        n = await self.pool.execute(
            "UPDATE users SET totp_secret = $2, totp_last_step = 0 WHERE username = $1",
            username,
            secret,
        )
        if n.endswith(" 0"):
            raise AuthError("no such user")
        return secret

    def totp_uri(self, username: str, secret: str) -> str:
        return pyotp.TOTP(secret).provisioning_uri(name=username, issuer_name="Delta India")

    async def get_user(self, username: str) -> User | None:
        r = await self.pool.fetchrow(
            "SELECT id, username, totp_secret IS NOT NULL AS has_totp, disabled FROM users"
            " WHERE username = $1",
            username,
        )
        return None if r is None else User(r["id"], r["username"], r["has_totp"], r["disabled"])

    async def _user_by_id(self, user_id: int) -> User:
        r = await self.pool.fetchrow(
            "SELECT id, username, totp_secret IS NOT NULL AS has_totp, disabled FROM users"
            " WHERE id = $1",
            user_id,
        )
        assert r is not None
        return User(r["id"], r["username"], r["has_totp"], r["disabled"])

    # ------------------------------------------------------------------ TOTP

    async def verify_totp(self, user: User, code: str, *, at: float | None = None) -> bool:
        """Accept the current code or one step either side. Each time step can be used once
        (replay protection), enforced with a conditional update."""
        code = code.strip().replace(" ", "")
        if not code.isdigit() or len(code) != 6:
            return False
        secret = await self.pool.fetchval("SELECT totp_secret FROM users WHERE id = $1", user.id)
        if not secret:
            return False
        totp = pyotp.TOTP(secret)
        now = time.time() if at is None else at
        step_now = int(now // totp.interval)
        for step in (step_now, step_now - 1, step_now + 1):
            if secrets.compare_digest(totp.at(step * totp.interval), code):
                updated = await self.pool.fetchval(
                    "UPDATE users SET totp_last_step = $2 WHERE id = $1 AND totp_last_step < $2"
                    " RETURNING id",
                    user.id,
                    step,
                )
                return updated is not None
        return False

    # ------------------------------------------------------------------ WebAuthn

    async def _save_challenge(self, purpose: str, user_id: int | None, challenge: bytes) -> str:
        cid = new_token()
        await self.pool.execute("DELETE FROM auth_challenges WHERE expires_at < now()")
        await self.pool.execute(
            "INSERT INTO auth_challenges (id, user_id, purpose, challenge, expires_at)"
            " VALUES ($1, $2, $3, $4, now() + interval '5 minutes')",
            cid,
            user_id,
            purpose,
            challenge,
        )
        return cid

    async def _take_challenge(self, cid: str, purpose: str) -> tuple[int | None, bytes]:
        r = await self.pool.fetchrow(
            "DELETE FROM auth_challenges WHERE id = $1 AND purpose = $2 AND expires_at > now()"
            " RETURNING user_id, challenge",
            cid,
            purpose,
        )
        if r is None:
            raise AuthError("challenge expired or unknown")
        return r["user_id"], bytes(r["challenge"])

    async def passkey_register_begin(self, user: User) -> dict[str, Any]:
        existing = await self.pool.fetch(
            "SELECT credential_id FROM webauthn_credentials WHERE user_id = $1", user.id
        )
        opts = generate_registration_options(
            rp_id=self.s.api_rp_id,
            rp_name="Delta India Platform",
            user_name=user.username,
            user_id=str(user.id).encode(),
            authenticator_selection=AuthenticatorSelectionCriteria(
                resident_key=ResidentKeyRequirement.PREFERRED,
                user_verification=UserVerificationRequirement.REQUIRED,
            ),
            exclude_credentials=[
                PublicKeyCredentialDescriptor(id=base64url_to_bytes(r["credential_id"]))
                for r in existing
            ],
        )
        cid = await self._save_challenge("register", user.id, opts.challenge)
        return {"challenge_id": cid, "options": jsonx.loads(options_to_json(opts))}

    async def passkey_register_finish(
        self, user: User, challenge_id: str, credential: dict[str, Any], name: str | None
    ) -> str:
        uid, challenge = await self._take_challenge(challenge_id, "register")
        if uid != user.id:
            raise AuthError("challenge belongs to another user")
        try:
            v = verify_registration_response(
                credential=credential,
                expected_challenge=challenge,
                expected_rp_id=self.s.api_rp_id,
                expected_origin=self.s.api_origin,
                require_user_verification=True,
            )
        except Exception as e:
            raise AuthError(f"passkey registration failed: {e}") from None
        cred_id = bytes_to_base64url(v.credential_id)
        await self.pool.execute(
            "INSERT INTO webauthn_credentials (credential_id, user_id, public_key, sign_count,"
            " transports, name) VALUES ($1,$2,$3,$4,$5::jsonb,$6)",
            cred_id,
            user.id,
            v.credential_public_key,
            v.sign_count,
            jsonx.dumps((credential.get("response") or {}).get("transports") or []).decode(),
            (name or "passkey")[:64],
        )
        return cred_id

    async def passkey_login_begin(self, username: str | None) -> dict[str, Any]:
        """With a username: offer that user's credentials. Without: discoverable login."""
        allow: list[PublicKeyCredentialDescriptor] = []
        user_id = None
        if username:
            user = await self.get_user(username)
            if user is not None:
                user_id = user.id
                rows = await self.pool.fetch(
                    "SELECT credential_id FROM webauthn_credentials WHERE user_id = $1", user.id
                )
                allow = [
                    PublicKeyCredentialDescriptor(id=base64url_to_bytes(r["credential_id"]))
                    for r in rows
                ]
        opts = generate_authentication_options(
            rp_id=self.s.api_rp_id,
            allow_credentials=allow or None,
            user_verification=UserVerificationRequirement.REQUIRED,
        )
        cid = await self._save_challenge("login", user_id, opts.challenge)
        return {"challenge_id": cid, "options": jsonx.loads(options_to_json(opts))}

    async def passkey_verify(
        self, challenge_id: str, credential: dict[str, Any], purpose: str = "login"
    ) -> User:
        _, challenge = await self._take_challenge(challenge_id, purpose)
        cred_id = str(credential.get("id") or credential.get("rawId") or "")
        row = await self.pool.fetchrow(
            "SELECT user_id, public_key, sign_count FROM webauthn_credentials"
            " WHERE credential_id = $1",
            cred_id,
        )
        if row is None:
            raise AuthError("unknown passkey")
        try:
            v = verify_authentication_response(
                credential=credential,
                expected_challenge=challenge,
                expected_rp_id=self.s.api_rp_id,
                expected_origin=self.s.api_origin,
                credential_public_key=bytes(row["public_key"]),
                credential_current_sign_count=row["sign_count"],
                require_user_verification=True,
            )
        except Exception as e:
            raise AuthError(f"passkey check failed: {e}") from None
        await self.pool.execute(
            "UPDATE webauthn_credentials SET sign_count = $2, last_used_at = now()"
            " WHERE credential_id = $1",
            cred_id,
            v.new_sign_count,
        )
        return await self._user_by_id(row["user_id"])

    async def passkey_stepup_begin(self, user: User) -> dict[str, Any]:
        rows = await self.pool.fetch(
            "SELECT credential_id FROM webauthn_credentials WHERE user_id = $1", user.id
        )
        if not rows:
            raise AuthError("no passkey registered")
        opts = generate_authentication_options(
            rp_id=self.s.api_rp_id,
            allow_credentials=[
                PublicKeyCredentialDescriptor(id=base64url_to_bytes(r["credential_id"]))
                for r in rows
            ],
            user_verification=UserVerificationRequirement.REQUIRED,
        )
        cid = await self._save_challenge("stepup", user.id, opts.challenge)
        return {"challenge_id": cid, "options": jsonx.loads(options_to_json(opts))}

    async def list_passkeys(self, user: User) -> list[dict[str, Any]]:
        rows = await self.pool.fetch(
            "SELECT credential_id, name, created_at, last_used_at FROM webauthn_credentials"
            " WHERE user_id = $1 ORDER BY created_at",
            user.id,
        )
        return [dict(r) for r in rows]

    async def delete_passkey(self, user: User, credential_id: str) -> bool:
        n: str = await self.pool.execute(
            "DELETE FROM webauthn_credentials WHERE user_id = $1 AND credential_id = $2",
            user.id,
            credential_id,
        )
        return n.endswith(" 1")

    # ------------------------------------------------------------------ devices + sessions

    async def list_devices(self, user: User) -> list[dict[str, Any]]:
        rows = await self.pool.fetch(
            "SELECT d.id, d.user_agent, d.first_ip, d.last_ip, d.first_seen, d.last_seen,"
            " d.revoked, (SELECT count(*) FROM sessions s WHERE s.device_id = d.id"
            " AND s.revoked_at IS NULL AND s.last_seen > now() - make_interval(mins => $2)"
            " AND s.created_at > now() - make_interval(hours => $3)) AS active_sessions"
            " FROM devices d WHERE d.user_id = $1 ORDER BY d.last_seen DESC",
            user.id,
            self.s.api_session_idle_min,
            self.s.api_session_max_h,
        )
        return [dict(r) for r in rows]

    async def revoke_device(self, user: User, device_id: int) -> bool:
        """Block the device (its cookie can no longer log in) and end its sessions."""
        async with self.pool.acquire() as conn, conn.transaction():
            n: str = await conn.execute(
                "UPDATE devices SET revoked = TRUE WHERE id = $1 AND user_id = $2",
                device_id,
                user.id,
            )
            await conn.execute(
                "UPDATE sessions SET revoked_at = now() WHERE device_id = $1 AND user_id = $2"
                " AND revoked_at IS NULL",
                device_id,
                user.id,
            )
        return n.endswith(" 1")

    async def list_sessions(self, user: User) -> list[dict[str, Any]]:
        """Live sessions (not revoked, within the absolute lifetime). `id` is a prefix of the
        stored hash: it identifies the session without revealing anything usable. It changes
        when the session's refresh token rotates."""
        rows = await self.pool.fetch(
            "SELECT left(s.id, 16) AS id, s.device_id, s.created_at, s.last_seen,"
            " s.auth_method, s.ip, d.user_agent,"
            " s.last_seen > now() - make_interval(mins => $2) AS active"
            " FROM sessions s LEFT JOIN devices d ON d.id = s.device_id"
            " WHERE s.user_id = $1 AND s.revoked_at IS NULL"
            " AND s.created_at > now() - make_interval(hours => $3)"
            " ORDER BY s.last_seen DESC",
            user.id,
            self.s.api_session_idle_min,
            self.s.api_session_max_h,
        )
        return [dict(r) for r in rows]

    async def revoke_session_prefix(self, user: User, prefix: str) -> bool:
        if len(prefix) != 16 or not all(ch in "0123456789abcdef" for ch in prefix):
            return False
        n: str = await self.pool.execute(
            "UPDATE sessions SET revoked_at = now() WHERE user_id = $1 AND left(id, 16) = $2"
            " AND revoked_at IS NULL",
            user.id,
            prefix,
        )
        return n.endswith(" 1")

    async def device(
        self, user: User, device_cookie: str, user_agent: str, ip: str
    ) -> tuple[int, bool]:
        """Returns (device_id, is_new)."""
        fp = sha256(device_cookie)
        r = await self.pool.fetchrow(
            "INSERT INTO devices (user_id, fingerprint, user_agent, first_ip, last_ip)"
            " VALUES ($1,$2,$3,$4,$4)"
            " ON CONFLICT (user_id, fingerprint) DO UPDATE SET last_ip = EXCLUDED.last_ip,"
            " last_seen = now(), user_agent = EXCLUDED.user_agent"
            " RETURNING id, revoked, (xmax = 0) AS inserted",
            user.id,
            fp,
            user_agent[:300],
            ip,
        )
        if r["revoked"]:
            raise AuthError("this device has been revoked")
        return r["id"], bool(r["inserted"])

    async def issue_session(
        self, user: User, *, method: str, device_id: int, new_device: bool, ip: str
    ) -> IssuedSession:
        if user.disabled:
            raise AuthError("user disabled")
        token, refresh = new_token(), new_token()
        now = datetime.now(UTC)
        await self.pool.execute(
            "INSERT INTO sessions (id, refresh_hash, user_id, device_id, refresh_expires_at,"
            " stepup_at, auth_method, ip) VALUES ($1,$2,$3,$4,$5,$6,$7,$8)",
            sha256(token),
            sha256(refresh),
            user.id,
            device_id,
            now + timedelta(days=self.s.api_refresh_days),
            now,  # a fresh login counts as a step-up
            method,
            ip,
        )
        sess = await self.get_session(token)
        assert sess is not None
        return IssuedSession(token, refresh, sess, new_device)

    async def get_session(self, token: str | None, *, touch: bool = True) -> Session | None:
        if not token:
            return None
        r = await self.pool.fetchrow(
            "SELECT s.id, s.user_id, s.device_id, s.created_at, s.last_seen, s.stepup_at,"
            " s.auth_method, s.revoked_at, u.username, u.disabled,"
            " u.totp_secret IS NOT NULL AS has_totp, d.revoked AS device_revoked"
            " FROM sessions s JOIN users u ON u.id = s.user_id"
            " LEFT JOIN devices d ON d.id = s.device_id WHERE s.id = $1",
            sha256(token),
        )
        if r is None or r["revoked_at"] is not None or r["disabled"] or r["device_revoked"]:
            return None
        now = datetime.now(UTC)
        if now - r["last_seen"] > timedelta(minutes=self.s.api_session_idle_min):
            return None
        if now - r["created_at"] > timedelta(hours=self.s.api_session_max_h):
            return None
        if touch:
            # used: this login arrived, so older refresh tokens are no longer accepted
            await self.pool.execute(
                "UPDATE sessions SET last_seen = now(), unconfirmed_refresh = '{}' WHERE id = $1",
                r["id"],
            )
        user = User(r["user_id"], r["username"], r["has_totp"], r["disabled"])
        return Session(
            r["id"],
            user,
            r["device_id"],
            r["created_at"],
            now if touch else r["last_seen"],
            r["stepup_at"],
            r["auth_method"],
        )

    async def refresh(self, refresh_token: str | None) -> tuple[str, str] | None:
        """Rotate: new session token + new refresh token. An old (already rotated) refresh token
        revokes the whole session: someone replayed it. Except while the newer login was never
        used: then its answer was lost (a phone that slept or lost its signal) and the same
        device is trying again."""
        if not refresh_token:
            return None
        h = sha256(refresh_token)
        async with self.pool.acquire() as conn, conn.transaction():
            r = await conn.fetchrow(
                "SELECT id, refresh_hash, refresh_expires_at, revoked_at, created_at"
                " FROM sessions WHERE refresh_hash = $1 OR $1 = ANY(unconfirmed_refresh)"
                " FOR UPDATE",
                h,
            )
            if r is None:
                await conn.execute(
                    "UPDATE sessions SET revoked_at = now() WHERE $1 = ANY(old_refresh)"
                    " AND revoked_at IS NULL",
                    h,
                )
                return None
            now = datetime.now(UTC)
            if (
                r["revoked_at"] is not None
                or r["refresh_expires_at"] < now
                or now - r["created_at"] > timedelta(hours=self.s.api_session_max_h)
            ):
                return None
            token, new_refresh = new_token(), new_token()
            # the present token coming back proves it arrived: only it is unconfirmed now
            await conn.execute(
                "UPDATE sessions SET id = $2, refresh_hash = $3, last_seen = now(),"
                " old_refresh = array_append(old_refresh, $4), unconfirmed_refresh ="
                " CASE WHEN $5 THEN ARRAY[$4] ELSE array_append(unconfirmed_refresh, $4) END"
                " WHERE id = $1",
                r["id"],
                sha256(token),
                sha256(new_refresh),
                r["refresh_hash"],
                r["refresh_hash"] == h,
            )
        return token, new_refresh

    async def ended_why(self, refresh_token: str | None) -> tuple[str, str] | None:
        """(user, why) for a login that could not be renewed, for the audit log."""
        r = await self.pool.fetchrow(
            "SELECT u.username, s.refresh_hash = $1 AS current, s.revoked_at, s.created_at,"
            " d.revoked AS device_revoked FROM sessions s JOIN users u ON u.id = s.user_id"
            " LEFT JOIN devices d ON d.id = s.device_id"
            " WHERE s.refresh_hash = $1 OR $1 = ANY(s.old_refresh)",
            sha256(refresh_token or ""),
        )
        if r is None:
            return None
        if not r["current"]:
            return r["username"], "an old login key was used again"
        if r["device_revoked"]:
            return r["username"], "the device was removed"
        if r["revoked_at"] is not None:
            return r["username"], "signed out or ended earlier"
        return r["username"], f"the {self.s.api_session_max_h} h limit"

    async def mark_stepup(self, session: Session) -> None:
        await self.pool.execute("UPDATE sessions SET stepup_at = now() WHERE id = $1", session.id)

    async def revoke(self, session_id: str) -> None:
        await self.pool.execute(
            "UPDATE sessions SET revoked_at = now() WHERE id = $1 AND revoked_at IS NULL",
            session_id,
        )

    async def revoke_user_sessions(self, username: str) -> int:
        res: str = await self.pool.execute(
            "UPDATE sessions SET revoked_at = now() FROM users u WHERE u.id = sessions.user_id"
            " AND u.username = $1 AND sessions.revoked_at IS NULL",
            username,
        )
        return int(res.split()[-1])
