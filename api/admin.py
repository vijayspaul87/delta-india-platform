"""Server-shell administration (no open sign-up). Run inside the api container:

python -m api.admin add-user NAME        create a user; prints the TOTP secret once
python -m api.admin reset-totp NAME      new TOTP secret (old one stops working)
python -m api.admin revoke-sessions NAME sign the user out everywhere
python -m api.admin disable-user NAME | enable-user NAME
python -m api.admin list-users
python -m api.admin list-devices NAME    devices that have logged in (revoked ones marked)
python -m api.admin enable-device ID     allow a device revoked from the app to log in again
python -m api.admin vapid                generate Web Push (VAPID) keys for .env
python -m api.admin ntfy-topic           generate a long random ntfy topic name for .env
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import sys

from api.auth import AuthStore
from engine.common.config import get_settings
from engine.common.db import connect_pool, migrate
from engine.common.trading.audit import audit


def vapid_keys() -> tuple[str, str]:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1())
    priv = key.private_numbers().private_value.to_bytes(32, "big")
    pub = key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    return _b64u(priv), _b64u(pub)


def _b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _print_secret(store: AuthStore, name: str, secret: str) -> None:
    print(f"\nTOTP for {name!r}. Add it to an authenticator app (Google Authenticator, 1Password,")
    print("Authy...): choose 'enter a setup key' and type the key below, or open the URI.\n")
    print(f"  setup key : {' '.join(secret[i : i + 4] for i in range(0, len(secret), 4))}")
    print(f"  URI       : {store.totp_uri(name, secret)}\n")
    print("This is shown once. Anyone with this key can generate your login codes.")


async def run(a: argparse.Namespace) -> int:
    if a.cmd == "vapid":
        priv, pub = vapid_keys()
        print("Add to .env:\n")
        print(f"VAPID_PRIVATE_KEY={priv}\nVAPID_PUBLIC_KEY={pub}")
        return 0
    if a.cmd == "ntfy-topic":
        import secrets

        topic = "delta-" + secrets.token_urlsafe(24).replace("_", "x").replace("-", "y")
        print("Add to .env, and subscribe to this topic in the ntfy phone app:\n")
        print(f"NTFY_TOPIC={topic}")
        print("\nKeep it private: on ntfy.sh anyone who knows the name can read the alerts.")
        return 0
    settings = get_settings()
    pool = await connect_pool(settings.postgres_dsn)
    try:
        await migrate(pool)
        store = AuthStore(pool, settings)
        if a.cmd == "add-user":
            if await store.get_user(a.name):
                print(f"user {a.name!r} already exists (use reset-totp)")
                return 1
            _, secret = await store.create_user(a.name)
            await audit(pool, "admin:shell", "user.create", a.name)
            _print_secret(store, a.name, secret)
        elif a.cmd == "reset-totp":
            secret = await store.reset_totp(a.name)
            await audit(pool, "admin:shell", "user.reset_totp", a.name)
            _print_secret(store, a.name, secret)
        elif a.cmd == "revoke-sessions":
            n = await store.revoke_user_sessions(a.name)
            await audit(pool, "admin:shell", "user.revoke_sessions", a.name, details={"n": n})
            print(f"revoked {n} session(s)")
        elif a.cmd in ("disable-user", "enable-user"):
            await pool.execute(
                "UPDATE users SET disabled = $2 WHERE username = $1",
                a.name,
                a.cmd == "disable-user",
            )
            await store.revoke_user_sessions(a.name)
            await audit(pool, "admin:shell", f"user.{a.cmd}", a.name)
            print("done")
        elif a.cmd == "list-users":
            for r in await pool.fetch(
                "SELECT u.username, u.disabled, u.created_at, count(w.*) AS passkeys"
                " FROM users u LEFT JOIN webauthn_credentials w ON w.user_id = u.id"
                " GROUP BY u.id ORDER BY u.id"
            ):
                print(f"{r['username']:<20} passkeys={r['passkeys']} disabled={r['disabled']}")
        elif a.cmd == "list-devices":
            for r in await pool.fetch(
                "SELECT d.id, d.revoked, d.last_seen, d.last_ip, d.user_agent FROM devices d"
                " JOIN users u ON u.id = d.user_id WHERE u.username = $1 ORDER BY d.id",
                a.name,
            ):
                print(
                    f"{r['id']:>5} revoked={r['revoked']!s:<5} last={r['last_seen']:%Y-%m-%d %H:%M}"
                    f" ip={r['last_ip']} {str(r['user_agent'])[:60]}"
                )
        elif a.cmd == "enable-device":
            n = await pool.execute("UPDATE devices SET revoked = FALSE WHERE id = $1", a.id)
            await audit(pool, "admin:shell", "device.enable", str(a.id))
            print("done" if n.endswith(" 1") else "no such device")
        return 0
    finally:
        await pool.close()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="api.admin")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for c in ("add-user", "reset-totp", "revoke-sessions", "disable-user", "enable-user"):
        sub.add_parser(c).add_argument("name")
    sub.add_parser("list-users")
    sub.add_parser("list-devices").add_argument("name")
    sub.add_parser("enable-device").add_argument("id", type=int)
    sub.add_parser("vapid")
    sub.add_parser("ntfy-topic")
    return asyncio.run(run(ap.parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main())
