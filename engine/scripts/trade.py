"""Manual trading CLI (Phase 3). Holds no API keys: it writes intents that go
Risk agent -> Execution agent, then waits for the outcome.

    python -m engine.scripts.trade place BTCUSD buy 1 --limit 49000
    python -m engine.scripts.trade place BTCUSD sell 1 --market --reduce-only
    python -m engine.scripts.trade place BTCUSD buy 1 --stop 51000 --limit 51050
    python -m engine.scripts.trade place BTCUSD buy 1 --limit 49000 --sl 47000 --tp 53000
    python -m engine.scripts.trade modify BTCUSD 12345 --price 49100 [--size 2]
    python -m engine.scripts.trade cancel BTCUSD 12345
    python -m engine.scripts.trade cancel-all [BTCUSD]
    python -m engine.scripts.trade close BTCUSD [--percent 50]
    python -m engine.scripts.trade close-all
    python -m engine.scripts.trade leverage BTCUSD 5
    python -m engine.scripts.trade kill --reason "..."      |  unkill
    python -m engine.scripts.trade status | intents | limits [set NAME VALUE [--symbol S]]

--key K makes a submit idempotent: running the same command twice with the same key
creates one intent and one order.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import json
import sys
import time
from decimal import Decimal
from typing import Any

import asyncpg

from engine.common.bus import RedisBus
from engine.common.config import get_settings
from engine.common.db import connect_pool, migrate
from engine.common.trading.intents import IntentRecord, IntentStore
from engine.common.trading.killswitch import get_kill_state, set_kill_state
from engine.common.trading.limits import FIELDS, LimitStore
from engine.common.trading.models import Action, OrderIntent
from engine.common.trading.streams import CONTROL, submit_intent

AGENTS = ("market_data", "risk", "execution", "reconciliation")


def actor() -> str:
    return f"cli:{getpass.getuser()}"


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="trade", description=__doc__.split("\n\n")[0])
    ap.add_argument("--timeout", type=float, default=30.0, help="seconds to wait for outcome")
    ap.add_argument("--key", help="idempotency key (same key = same order)")
    ap.add_argument("--json", action="store_true", help="print raw JSON")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("place")
    p.add_argument("symbol")
    p.add_argument("side", choices=["buy", "sell"])
    p.add_argument("size", type=int)
    p.add_argument("--limit", type=Decimal, help="limit price")
    p.add_argument("--market", action="store_true")
    p.add_argument("--stop", type=Decimal, help="stop trigger price (stop-loss order)")
    p.add_argument("--take-profit", type=Decimal, help="trigger price (take-profit order)")
    p.add_argument("--trail", type=Decimal, help="trailing amount")
    p.add_argument("--trigger", choices=["mark_price", "last_traded_price", "spot_price"])
    p.add_argument("--post-only", action="store_true")
    p.add_argument("--reduce-only", action="store_true")
    p.add_argument("--ioc", action="store_true", help="time in force IOC (default GTC)")
    p.add_argument("--sl", type=Decimal, help="bracket stop-loss trigger")
    p.add_argument("--sl-limit", type=Decimal)
    p.add_argument("--tp", type=Decimal, help="bracket take-profit trigger")
    p.add_argument("--tp-limit", type=Decimal)

    m = sub.add_parser("modify")
    m.add_argument("symbol")
    m.add_argument("order_id", type=int)
    m.add_argument("--size", type=int, help="new TOTAL size")
    m.add_argument("--price", type=Decimal, help="new limit price")
    m.add_argument("--stop", type=Decimal, help="new stop price")

    c = sub.add_parser("cancel")
    c.add_argument("symbol")
    c.add_argument("order_id")

    ca = sub.add_parser("cancel-all")
    ca.add_argument("symbol", nargs="?")

    cl = sub.add_parser("close")
    cl.add_argument("symbol")
    cl.add_argument("--percent", type=Decimal, default=Decimal(100))

    sub.add_parser("close-all")

    lv = sub.add_parser("leverage")
    lv.add_argument("symbol")
    lv.add_argument("leverage", type=Decimal)

    k = sub.add_parser("kill", help="cancel all orders and flatten all positions")
    k.add_argument("--reason", default="manual kill from CLI")
    sub.add_parser("unkill", help="release the kill switch")
    sub.add_parser("status")
    it = sub.add_parser("intents")
    it.add_argument("-n", type=int, default=20)
    lm = sub.add_parser("limits")
    lm.add_argument("op", nargs="?", choices=["set"])
    lm.add_argument("name", nargs="?")
    lm.add_argument("value", nargs="?")
    lm.add_argument("--symbol", default="*")
    return ap


def intent_from_args(a: argparse.Namespace) -> OrderIntent:
    key = a.key
    if a.cmd == "place":
        if a.market:
            kind = "market"
        elif a.stop is not None or a.take_profit is not None or a.trail is not None:
            prefix = "take_profit" if a.take_profit is not None else "stop"
            kind = f"{prefix}_{'limit' if a.limit is not None else 'market'}"
        else:
            kind = "limit"
        return OrderIntent.create(
            "manual", Action.PLACE, a.symbol, idempotency_key=key,
            side=a.side, size=a.size, kind=kind, limit_price=a.limit,
            stop_price=a.stop if a.stop is not None else a.take_profit,
            trail_amount=a.trail, stop_trigger_method=a.trigger,
            post_only=a.post_only or None, reduce_only=a.reduce_only or None,
            time_in_force="ioc" if a.ioc else None,
            bracket_stop_loss_price=a.sl, bracket_stop_loss_limit_price=a.sl_limit,
            bracket_take_profit_price=a.tp, bracket_take_profit_limit_price=a.tp_limit,
        )  # fmt: skip
    if a.cmd == "modify":
        return OrderIntent.create("manual", Action.MODIFY, a.symbol, idempotency_key=key,
                                  order_id=a.order_id, size=a.size, limit_price=a.price,
                                  stop_price=a.stop)  # fmt: skip
    if a.cmd == "cancel":
        ref = {"order_id": int(a.order_id)} if a.order_id.isdigit() else {
            "client_order_id": a.order_id}  # fmt: skip
        return OrderIntent.create("manual", Action.CANCEL, a.symbol, idempotency_key=key, **ref)
    if a.cmd == "cancel-all":
        return OrderIntent.create("manual", Action.CANCEL_ALL, a.symbol, idempotency_key=key)
    if a.cmd == "close":
        return OrderIntent.create("manual", Action.CLOSE_POSITION, a.symbol,
                                  idempotency_key=key, percent=a.percent)  # fmt: skip
    if a.cmd == "close-all":
        return OrderIntent.create("manual", Action.CLOSE_ALL, idempotency_key=key)
    if a.cmd == "leverage":
        return OrderIntent.create("manual", Action.SET_LEVERAGE, a.symbol, idempotency_key=key,
                                  leverage=a.leverage)  # fmt: skip
    raise ValueError(a.cmd)


async def wait_final(store: IntentStore, rec: IntentRecord, wait_s: float) -> IntentRecord:
    deadline = time.monotonic() + wait_s
    cur = rec
    while not cur.status.final and time.monotonic() < deadline:
        await asyncio.sleep(0.25)
        got = await store.get(rec.intent.id)
        cur = got or cur
    return cur


def show(obj: Any, as_json: bool) -> None:
    if as_json:
        print(json.dumps(obj, indent=2, default=str))
        return
    if isinstance(obj, dict):
        for k, v in obj.items():
            if v is not None:
                print(
                    f"  {k:>14}: {json.dumps(v, default=str) if isinstance(v, dict | list) else v}"
                )
    else:
        print(obj)


async def cmd_status(pool: asyncpg.Pool, bus: RedisBus, as_json: bool) -> None:
    kill = await get_kill_state(pool)
    health = {a: await bus.health(a) for a in AGENTS}
    orders = await pool.fetch(
        "SELECT id, origin, symbol, side, size, unfilled_size, order_type, limit_price,"
        " stop_price, state FROM orders WHERE state IN ('open','pending') ORDER BY id"
    )
    positions = await pool.fetch(
        "SELECT symbol, size, entry_price, liquidation_price, unrealized_pnl FROM positions"
    )
    if as_json:
        show({"kill_switch": {"active": kill.active, "reason": kill.reason},
              "agents": health, "open_orders": [dict(r) for r in orders],
              "positions": [dict(r) for r in positions]}, True)  # fmt: skip
        return
    print(f"kill switch : {'ACTIVE - ' + str(kill.reason) if kill.active else 'off'}")
    for a, h in health.items():
        age = f"{time.time() - h['ts']:.0f}s ago" if h and "ts" in h else "-"
        print(f"agent {a:<15}: {'up (' + age + ')' if h else 'DOWN / no heartbeat'}")
    print(f"open orders : {len(orders)}")
    for r in orders:
        px = r["limit_price"] or r["stop_price"] or "mkt"
        print(f"  #{r['id']} {r['symbol']} {r['side']} {r['unfilled_size']}/{r['size']} "
              f"{r['order_type']} @ {px}  [{r['origin']}]")  # fmt: skip
    print(f"positions   : {len(positions)}")
    for r in positions:
        print(f"  {r['symbol']} {r['size']:+} entry {r['entry_price']} liq "
              f"{r['liquidation_price']} uPnL {r['unrealized_pnl']}")  # fmt: skip


async def run(a: argparse.Namespace) -> int:
    settings = get_settings()
    pool = await connect_pool(settings.postgres_dsn)
    await migrate(pool)
    bus = RedisBus.from_url(settings.redis_url)
    store = IntentStore(pool)
    try:
        if a.cmd == "status":
            await cmd_status(pool, bus, a.json)
            return 0
        if a.cmd == "intents":
            rows = await pool.fetch(
                "SELECT id, created_at, origin, action, symbol, status, reject_reason, error"
                " FROM order_intents ORDER BY created_at DESC LIMIT $1",
                a.n,
            )
            for r in rows:
                why = r["reject_reason"] or r["error"] or ""
                print(f"{r['created_at']:%H:%M:%S} {r['status']:<10} {r['action']:<14} "
                      f"{r['symbol'] or '*':<10} {r['origin']:<10} {r['id']} {why}")  # fmt: skip
            return 0
        if a.cmd == "limits":
            ls = LimitStore(pool)
            if a.op == "set":
                if a.name not in FIELDS or a.value is None:
                    print(f"usage: limits set NAME VALUE; names: {sorted(FIELDS)}")
                    return 2
                await ls.set(a.name, json.loads(a.value), actor=actor(), scope=a.symbol)
            sym = None if a.symbol == "*" else a.symbol
            show((await ls.load(sym)).model_dump(mode="json"), a.json)
            return 0
        if a.cmd == "kill":
            # Never requires step-up (PLAN.md §8). DB state first, so Risk blocks new risk
            # even if the Execution agent is down; then tell Execution to flatten.
            await set_kill_state(pool, True, actor=actor(), reason=a.reason, flatten=True)
            await bus.publish_json(CONTROL, "kill", {"reason": a.reason, "by": actor()})
            print("KILL SWITCH ACTIVE: cancelling all orders and closing all positions.")
            print("Check with: trade status   |   release with: trade unkill")
            return 0
        if a.cmd == "unkill":
            await set_kill_state(pool, False, actor=actor(), reason="released from CLI")
            print("kill switch released")
            return 0

        intent = intent_from_args(a)
        rec, created = await submit_intent(pool, bus, intent, actor=actor())
        if not created:
            print(f"idempotency key {a.key!r} already used: showing the original intent")
        final = await wait_final(store, rec, a.timeout)
        show(final.summary(), a.json)
        if not final.status.final:
            print(f"(still {final.status.value} after {a.timeout:.0f}s - are the agents running?)")
            return 3
        return 0 if final.status.value == "done" else 1
    finally:
        await bus.aclose()
        await pool.close()


def main(argv: list[str] | None = None) -> int:
    a = build_parser().parse_args(argv)
    try:
        return asyncio.run(run(a))
    except ValueError as e:  # bad order parameters (pydantic validation)
        print(f"invalid request: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
