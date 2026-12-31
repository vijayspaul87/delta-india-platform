"""End-to-end test server for the web app (Playwright, web/e2e).

Runs in ONE process, against a throwaway database and Redis prefix:
- the real control API (create_app) serving the built web app from web/dist,
- the real Risk, Execution and Reconciliation agents, trading against the fake exchange,
- a small market feed: a moving mark price, live 1m candles, and the fills the private
  WebSocket would deliver (the fake exchange has no WS),
- a few test-only hooks under /__e2e__ (fresh TOTP code, expire step-up). They exist only in
  this module, never in the production app.

    DELTA_TEST_PG_DSN=... DELTA_TEST_REDIS_URL=... python -m api.tests.e2e_server

Testnet-only fake: no Delta keys, no network access.
"""

from __future__ import annotations

import asyncio
import json
import os
import random
import time
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import asyncpg
import pyotp
import uvicorn
from fastapi import APIRouter, FastAPI

from api.admin import vapid_keys
from api.app import create_app
from api.auth import AuthStore
from engine.agents.execution.agent import ExecutionAgent
from engine.agents.reconciliation.agent import ReconciliationAgent
from engine.agents.risk.agent import RiskAgent
from engine.common import jsonx
from engine.common.bus import RedisBus
from engine.common.config import Settings
from engine.common.db import connect_pool, migrate
from engine.common.delta.client import DeltaClient
from engine.common.marketdata.events import Candle, Fill, MarkPrice
from engine.common.products import ProductCache
from engine.common.secrets import DeltaCredentials, KeyKind
from engine.common.trading.state import add_wallet_snapshot
from engine.tests.fakes.fake_delta import PRODUCTS, FakeDelta
from engine.tests.integration.conftest import bots_on

REPO = Path(__file__).resolve().parent.parent.parent
USER = "e2e"
EXTRA = {  # product fields the UI shows (units as in Delta's products API)
    "initial_margin": "1",
    "maintenance_margin": "0.5",
    "maker_commission_rate": "0.0002",
    "taker_commission_rate": "0.0005",
    "default_leverage": "10",
    "settling_asset": {"symbol": "USD"},
    "quoting_asset": {"symbol": "USD"},
}


class FeedFake(FakeDelta):
    """Fake exchange that also reports fills, as the private WebSocket would."""

    def __init__(self) -> None:
        super().__init__()
        for p in self.products.values():
            p.update(EXTRA)
        self.balance = Decimal(100_000)
        self.fill_events: list[Fill] = []
        self.seq = 0

    def _fill(self, o: dict[str, Any], price: Decimal) -> None:
        size = o["unfilled_size"]
        super()._fill(o, price)
        self.seq += 1
        self.fill_events.append(
            Fill(
                symbol=o["product_symbol"],
                fill_id=uuid.uuid4().hex,
                order_id=o["id"],
                client_order_id=o.get("client_order_id"),
                side=o["side"],
                size=Decimal(size),
                price=price,
                role="taker",
                reason="normal",
                position_after=Decimal(self.positions.get(o["product_symbol"], 0)),
                seq=self.seq,
                ts_us=int(time.time() * 1e6),
            )
        )


async def market_feed(pool: asyncpg.Pool, bus: RedisBus, fake: FeedFake) -> None:
    """Mark prices (random walk), live 1m candles and fills, twice a second."""
    rng = random.Random(7)  # noqa: S311 - fake prices
    tick = 0
    while True:
        tick += 1
        now = datetime.now(UTC)
        start = now.replace(second=0, microsecond=0)
        for sym in ("BTCUSD", "ETHUSD"):
            px = fake.marks[sym] * Decimal(1 + rng.uniform(-0.0002, 0.0002))
            px = px.quantize(Decimal("0.1") if sym == "BTCUSD" else Decimal("0.01"))
            fake.marks[sym] = px
            await pool.execute(
                "INSERT INTO mark_prices (ts, symbol, price) VALUES ($1,$2,$3)"
                " ON CONFLICT DO NOTHING",
                now,
                sym,
                px,
            )
            row = await pool.fetchrow(
                "INSERT INTO candles (symbol, resolution, ts, open, high, low, close, volume,"
                " source, closed) VALUES ($1,'1m',$2,$3,$3,$3,$3,1,'ws',false)"
                " ON CONFLICT (symbol, resolution, is_mark, ts) DO UPDATE SET"
                " high = GREATEST(candles.high, $3), low = LEAST(candles.low, $3), close = $3,"
                " volume = candles.volume + 1 RETURNING open, high, low, close, volume",
                sym,
                start,
                px,
            )
            await pool.execute(
                "INSERT INTO ticks (ts, symbol, price, size, buyer_role) VALUES ($1,$2,$3,$4,$5)"
                " ON CONFLICT DO NOTHING",
                now,
                sym,
                px,
                Decimal(rng.randint(1, 50)),
                rng.choice(("taker", "maker")),
            )
            await bus.publish(MarkPrice(symbol=sym, price=px, ts_us=int(now.timestamp() * 1e6)))
            await bus.publish(
                Candle(
                    symbol=sym,
                    resolution="1m",
                    start_s=int(start.timestamp()),
                    open=row["open"],
                    high=row["high"],
                    low=row["low"],
                    close=row["close"],
                    volume=row["volume"],
                )
            )
        while fake.fill_events:
            await bus.publish(fake.fill_events.pop(0))
        if tick % 6 == 1:  # an order book snapshot every 3 s, around the mark
            for sym, step in (("BTCUSD", Decimal("0.5")), ("ETHUSD", Decimal("0.05"))):
                m = fake.marks[sym]
                bids = [[str(m - step * (i + 1)), str(rng.randint(1, 400))] for i in range(20)]
                asks = [[str(m + step * (i + 1)), str(rng.randint(1, 400))] for i in range(20)]
                await pool.execute(
                    "INSERT INTO orderbook_snapshots (ts, symbol, seq, bids, asks)"
                    " VALUES ($1, $2, $3, $4::jsonb, $5::jsonb) ON CONFLICT DO NOTHING",
                    now,
                    sym,
                    tick,
                    jsonx.dumps(bids).decode(),
                    jsonx.dumps(asks).decode(),
                )
            # walls in the BTC book (the chart's Big orders layer): a buy wall under the price,
            # a sell wall over it
            m = fake.marks["BTCUSD"]
            await pool.executemany(
                "INSERT INTO book_walls (ts, symbol, side, price, bucket, size, mult)"
                " VALUES ($1, 'BTCUSD', $2, $3, $3, $4, $5)",
                [(now, "buy", (m - 150).quantize(Decimal(50)), Decimal(42_000), 12.0),
                 (now, "sell", (m + 200).quantize(Decimal(50)), Decimal(30_000), 9.0)],
            )  # fmt: skip
        await asyncio.sleep(0.5)


async def seed(pool: asyncpg.Pool) -> str:
    # an hour of small BTC trades and two big ones (the chart's Big orders bubbles)
    now = datetime.now(UTC)
    btc = Decimal(49_850)
    small = [(now - timedelta(seconds=90 * i), "BTCUSD", btc, Decimal(5 + i % 20),
              "taker" if i % 2 else "maker") for i in range(1, 40)]  # fmt: skip
    big = [(now - timedelta(minutes=25), "BTCUSD", btc + 20, Decimal(6_000), "taker"),
           (now - timedelta(minutes=12), "BTCUSD", btc - 30, Decimal(9_000), "maker")]  # fmt: skip
    await pool.executemany(
        "INSERT INTO ticks (ts, symbol, price, size, buyer_role) VALUES ($1, $2, $3, $4, $5)"
        " ON CONFLICT DO NOTHING",
        small + big,
    )
    for p in PRODUCTS:
        raw = {**p, **EXTRA, "contract_unit_currency": p["symbol"].removesuffix("USD")}
        await pool.execute(
            "INSERT INTO products (id, symbol, contract_type, state, tick_size, contract_value,"
            " raw) VALUES ($1,$2,$3,$4,$5,$6,$7::jsonb) ON CONFLICT (id) DO NOTHING",
            p["id"],
            p["symbol"],
            p["contract_type"],
            p["state"],
            Decimal(p["tick_size"]),
            Decimal(p["contract_value"]),
            jsonx.dumps(raw).decode(),
        )
    # closed 1m candles so the chart has history: 4 hours by default, more with
    # E2E_SEED_MINUTES (e.g. 20000 to look at the chart indicator after its warm-up)
    minutes = int(os.environ.get("E2E_SEED_MINUTES", "240"))
    rng = random.Random(1)  # noqa: S311 - fake prices
    end = datetime.now(UTC).replace(second=0, microsecond=0)
    for sym, px in (("BTCUSD", 50_000.0), ("ETHUSD", 3_000.0)):
        rows = []
        for i in range(minutes, 0, -1):
            o = px
            px *= 1 + rng.uniform(-0.001, 0.001)
            hi, lo = max(o, px) * 1.0004, min(o, px) * 0.9996
            rows.append((sym, end - timedelta(minutes=i), o, hi, lo, px))
        for mark in (False, True):  # traded and mark price history
            await pool.executemany(
                "INSERT INTO candles (symbol, resolution, is_mark, ts, open, high, low, close,"
                " volume, source) VALUES ($1,'1m',$2,$3,$4,$5,$6,$7,10,'rest')"
                " ON CONFLICT DO NOTHING",
                [(s, mark, t, *(Decimal(str(round(v, 1))) for v in vals)) for s, t, *vals in rows],
            )
    # E2E_SEED_PAPER=n: n closed paper trades over the last days (to look at the Paper journal)
    for i in range(int(os.environ.get("E2E_SEED_PAPER", "0"))):
        won = rng.random() < 0.45
        long_ = rng.random() < 0.5
        strat = rng.choice(["pullback", "ob_zones", "confluence", "missed_retest"])
        t = end - timedelta(hours=3 * i + 1)
        pnl = Decimal(str(round(rng.uniform(8, 12) if won else -rng.uniform(4, 5.5), 2)))
        entry = Decimal(str(round(50_000 + rng.uniform(-900, 900), 1)))
        await pool.execute(
            "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
            " take_profit, risk_usd, setup_id, opened_at, filled_at, closed_at, result, pnl_usd,"
            " exit_price) VALUES ('paper',$1,'BTCUSD',$2,20,$3,$4,$5,5,$6,$7,$7,$8,$9,$10,$11)",
            strat, "buy" if long_ else "sell", entry, entry - 250 if long_ else entry + 250,
            entry + 500 if long_ else entry - 500, f"seed{i}", t,
            t + timedelta(minutes=rng.randint(10, 240)), "tp" if won else "sl", pnl,
            (entry + 500 if long_ else entry - 500)
            if won else (entry - 250 if long_ else entry + 250),
        )  # fmt: skip
    # two ideas nobody took, replayed (Bot -> Ideas, "If you had taken the missed ideas")
    for t, kind, side, hours, out, px, r, usd in (
        (4000, "signal.retest", "sell", 20, "stop", 50300, -1.17, -350.15),
        (5000, "signal.failed", "sell", 26, "target", 49400, 1.93, 579.0),
    ):
        aid = await pool.fetchval(
            "INSERT INTO alert_log (ts, severity, kind, title, channels, payload) VALUES"
            " (now() - make_interval(hours => $1), 'important', $2, 'idea', '{}', $3::jsonb)"
            " RETURNING id",
            hours, kind,
            jsonx.dumps({"id": f"BTCUSD:7:{t}", "symbol": "BTCUSD", "side": side, "entry": 50000,
                         "stop": 50300, "target_2r": 49400,
                         "trend": "down" if out == "stop" else "up"}).decode(),
        )  # fmt: skip
        await pool.execute(
            "INSERT INTO idea_results (alert_id, outcome, exit_price, exit_at, r, best_r, pnl_usd,"
            " room_outcome, room_r, room_usd)"
            " VALUES ($1, $2, $3, now() - interval '3 hours', $4, 1.2, $5, $6, $7, $8)",
            aid, out, px, r, usd, *(("open", 0.4, 120) if out == "stop" else ("trail", 0.9, 270)),
        )  # fmt: skip
    await pool.execute(
        "INSERT INTO alert_log (severity, kind, title, body, channels) VALUES"
        " ('info', 'test', 'E2E seeded alert', 'details', '{\"mattermost\": \"sent\"}'::jsonb)"
    )
    await add_wallet_snapshot(pool, [{"asset_symbol": "USD", "balance": "100000"}])
    # the weekly test: one strategy held on older prices, one only worked lately
    from engine.analysis import longcheck, tuneup

    for name, old, now_r in (("ob_bands", 0.14, 0.56), ("ob_zones_7m", -0.2, 0.33)):
        saved = await pool.fetchval("SELECT params FROM strategies WHERE name = $1", name)
        await pool.execute(
            "INSERT INTO strategy_tuneups (strategy, days, base, verdict, note)"
            " VALUES ($1, 180, $2::jsonb, 'keep', 'seeded')",
            name, json.dumps({
                "all": {"trades": 53, "avg_r": now_r}, "first": 0.2, "second": 0.4,
                "tested": longcheck.key(tuneup._saved_params(name, saved)),
                "older": {"days": 500, "trades": 92, "avg_r": old, "max_dd_pct": 9.0}}),
        )  # fmt: skip
    # OB zones' paper trades around its settings change (Bot -> Overview, "Where each bot is")
    for i, (days, r) in enumerate([(9, -1.0), (8, 2.4), (6, -1.0), (2.5, 1.8), (2, -1.0),
                                   (1.6, 0.6), (1.2, -0.4)]):  # fmt: skip
        await pool.execute(
            "INSERT INTO bot_trades (setup_id, strategy, symbol, side, mode, size, entry,"
            " stop_loss, take_profit, opened_at, filled_at, closed_at, result, r_mult, risk_usd,"
            " pnl_usd) SELECT $1, 'ob_zones_7m', 'BTCUSD', 'buy', 'paper', 1, 50000, 49500, 51000,"
            " t, t, t + interval '2 hours', 'trail', $3::numeric, 5, $3::numeric * 5"
            " FROM (SELECT now() - make_interval(secs => $2) AS t) x",
            f"zones{i}", days * 86400.0, r,
        )  # fmt: skip
    # Bot ledger: one open paper trade near the mark and two closed today (Dashboard bot card).
    # x.t: 8 hours ago, but never before midnight UTC, or "today" is empty in the early hours.
    await pool.execute(
        "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
        " take_profit, risk_usd, setup_id, opened_at, closed_at, exit_price, result,"
        " pnl_usd, fees_usd) SELECT v.* FROM (SELECT greatest(now() - interval '8 hours',"
        " date_trunc('day', now(), 'UTC')) AS t) x CROSS JOIN LATERAL (VALUES"
        " ('paper','ob_bands','BTCUSD','buy',20,49900,49600,50500,5,'e2e-open',"
        "  now() - interval '40 min',NULL,NULL,NULL,NULL,NULL),"
        " ('paper','ob_bands','ETHUSD','sell',30,3020,3050,2960,5,'e2e-tp',"
        "  x.t + (now() - x.t) * 0.4,x.t + (now() - x.t) * 0.6,2960,'tp',9.6,0.4),"
        " ('paper','ob_bands','BTCUSD','buy',20,50100,49800,50700,5,'e2e-sl',"
        "  x.t,x.t + (now() - x.t) * 0.1,49800,'sl',-5.2,0.2)) v"
    )
    await pool.execute(  # a limit entry waiting for the pullback
        "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
        " take_profit, risk_usd, setup_id, entry_kind, expires_at)"
        " VALUES ('paper','ob_bands','ETHUSD','buy',50,2990,2960,3050,5,'e2e-limit','limit',"
        " now() + interval '10 min')"
    )
    # Deploy history, as the deployer leaves it (wide rows: catches phone layout overflow).
    await pool.execute(
        "INSERT INTO deploy_state (id, head, origin_main, recent) VALUES (1, $1, $1, $2::jsonb)",
        "7c5a2a8" + "0" * 33,
        '[{"sha": "7c5a2a8000000000000000000000000000000000", "subject": "Weekly backup check",'
        ' "author": "Claude", "date": "2026-12-13T09:00:00+00:00"}]',
    )
    await pool.executemany(
        "INSERT INTO deploy_requests (kind, target, status, requested_by, previous, started_at,"
        " finished_at, message) VALUES ('deploy', $1, 'done', $2, $3, now(), now(), $4)",
        [
            (t, "mattermost:8weqyqbhffgdjk38989cp7g57h", p, f"running {t[:7]}")
            for t, p in (("a772b21" + "0" * 33, "f6c6544"), ("7c5a2a8" + "0" * 33, "a772b21"))
        ],
    )
    # Confluence ideas (Bot -> Confluence): a STRONG buy that won in paper, an open sell
    ideas = ((1000, "buy", True, 5, "tp"), (2000, "sell", False, 1, None))
    for t, side, strong, hours, res in ideas:
        await pool.execute(
            "INSERT INTO alert_log (ts, severity, kind, title, channels, payload) VALUES"
            " (now() - make_interval(hours => $1), 'important', 'signal.confluence', 'idea',"
            " '{}', $2::jsonb)",
            hours,
            jsonx.dumps({"id": f"BTCUSD:7:{t}", "symbol": "BTCUSD", "side": side,
                        "score": 8 if strong else 6, "max": 8, "strong": strong,
                        "entry": 50000, "stop": 49700 if side == "buy" else 50300,
                        "target_2r": 50600 if side == "buy" else 49400, "trend": "up"}).decode(),
        )  # fmt: skip
        await pool.execute(
            "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
            " take_profit, risk_usd, setup_id, opened_at, filled_at, closed_at, result, pnl_usd)"
            " VALUES ('paper','confluence','XRPUSD',$1,1,50000,49700,50600,5,$2,now(),now(),"
            " CASE WHEN $3::text IS NULL THEN NULL ELSE now() END, $3, $4)",
            side, f"confluence:BTCUSD:{t}", res, 10 if res else None,
        )  # fmt: skip
    # a FRVP POC retest (Bot -> Ideas): an ETH buy that hit its 2R target in paper
    await pool.execute(
        "INSERT INTO alert_log (ts, severity, kind, title, channels, payload) VALUES"
        " (now() - interval '3 hours', 'important', 'signal.frvp', 'idea', '{}', $1::jsonb)",
        jsonx.dumps({"id": "ETHUSD:7:3000", "symbol": "ETHUSD", "side": "buy", "entry": 3405,
                      "stop": 3390, "target_2r": 3435, "trend": "up", "level": 3398,
                      "why": "retest of the FRVP 1 POC 3,398.0 (swing up) with the 4h trend"
                      " up: a 7m candle rejected it"}).decode(),
    )  # fmt: skip
    await pool.execute(
        "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
        " take_profit, risk_usd, setup_id, opened_at, filled_at, closed_at, result, pnl_usd)"
        " VALUES ('paper','frvp_poc','ETHUSD','buy',1,3405,3390,3435,5,'frvp_poc:ETHUSD:3000',"
        " now(),now(),now(),'tp',10)"
    )
    # Autopilot (Bot -> Autopilot): a few closed trades per book, one open, a playbook
    ap_rows = [
        (
            "BTCUSD",
            "buy",
            50000,
            49750,
            50750,
            50750,
            "tp",
            "tp",
            "take-profit hit",
            2.86,
            3.0,
            0.4,
            "idea",
            "OB zone idea",
            "rejected at a 30m demand zone",
            "structure",
            0.5,
            7,
        ),
        (
            "BTCUSD",
            "sell",
            50400,
            50650,
            49650,
            50400,
            "trail",
            "be",
            "stopped at break-even (no loss)",
            -0.08,
            1.3,
            0.2,
            "confluence",
            "Confluence",
            "7/8 indicators agree",
            "ATR floor",
            0.5,
            5,
        ),
        (
            "XAUTUSD",
            "buy",
            4000,
            3990,
            4025,
            3990,
            "sl",
            "sl",
            "stop-loss hit (the setup failed)",
            -1.04,
            0.6,
            1.0,
            "frvp",
            "FRVP POC",
            "retest of the FRVP 1 POC held",
            "structure",
            0.25,
            3,
        ),
        (
            "XAUTUSD",
            "sell",
            4030,
            4038,
            4010,
            4016,
            "trail",
            "trail",
            "trailing stop hit (profit locked)",
            1.71,
            2.2,
            0.3,
            "retest",
            "Retest",
            "a missed idea's level came back and held",
            "% floor",
            0.2,
            2,
        ),
    ]
    for (sym, side, en, sl, tp, ex, res, reason, text, r, mfe, mae, setup, sname, why,
         method, rpct, hours) in ap_rows:  # fmt: skip
        await pool.execute(
            "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
            " take_profit, risk_usd, setup_id, opened_at, filled_at, closed_at, exit_price,"
            " result, pnl_usd, r_mult, exit_reason, note, mfe_r, mae_r, runner_managed,"
            " context, plan, lesson) VALUES ('paper','autopilot',$1,$2,20,$3,$4,$5,5,$6,"
            " now() - make_interval(hours => $7), now() - make_interval(hours => $7),"
            " now() - make_interval(hours => $7) + interval '40 minutes', $8, $9,"
            " $10::numeric * 5, $10::numeric,"
            " $11, $12, $13, $14, TRUE, $15::jsonb, $16::jsonb, $17)",
            sym, side, en, sl, tp, f"autopilot:{sym}:{hours}", hours, ex, res, r, reason, text,
            mfe, mae,
            jsonx.dumps({"setup": setup, "setup_name": sname, "signal_why": why,
                          "session": "London", "trend_4h": "up"}).decode(),
            jsonx.dumps({"stop_method": method, "risk_pct": rpct, "risk_atr": 1.2}).decode(),
            f"{'Worked' if r > 0 else 'Lost'}: {text}; best {mfe:+.1f}R, worst {-mae:+.1f}R.",
        )  # fmt: skip
    # key levels learned from past prices (the chart alerts and Jarvis read them)
    last_btc = float(await pool.fetchval(
        "SELECT close FROM candles WHERE symbol = 'BTCUSD' AND resolution = '1m'"
        " ORDER BY ts DESC LIMIT 1"
    ))  # fmt: skip
    now_s = int(datetime.now(UTC).timestamp())
    await pool.executemany(
        "INSERT INTO key_levels (symbol, price, lo, hi, touches, tests, held, broke, hold_rate,"
        " strong, first_ts, last_ts) VALUES ('BTCUSD', $1, $2, $3, $4, $5, $6, $7, $8, $9, $10,"
        " $10)",
        [(last_btc + d, last_btc + d - 40, last_btc + d + 40, t, h + b, h, b,
          round(h / (h + b), 3) if h + b else None, strong, now_s - 86400 * 20)
         for d, t, h, b, strong in ((-1200, 4, 3, 1, True), (900, 3, 2, 0, True),
                                    (-600, 2, 0, 3, False))],
    )  # fmt: skip
    # AI trade reviews (journal): the newest closed gold trade of the removed autopilot (its
    # history stays), reviewed at entry and
    # exit, one question about it; a general /ask answer; a digest of what to improve
    gold = await pool.fetchval(
        "SELECT id FROM bot_trades WHERE strategy = 'autopilot' AND symbol = 'XAUTUSD'"
        " AND closed_at IS NOT NULL ORDER BY coalesce(filled_at, opened_at) DESC LIMIT 1"
    )
    gkey = f"paper:{gold}"
    await pool.executemany(
        "INSERT INTO trade_reviews (trade_key, mode, strategy, symbol, side, phase, question,"
        " grade, verdict, analysis, improve, tags, r_mult, model, created_by, created_at)"
        " VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,'e2e',$14,"
        " now() - make_interval(mins => $15))",
        [
            (gkey, "paper", "autopilot", "XAUTUSD", "sell", "open", None, "B",
             "Clean retest short with the trend; stop a little tight for gold.",
             "- 4h trend down, retest of the broken zone held\n- stop 0.9 ATR above",
             "Give gold stops 1.2 ATR.", ["with_trend", "good_location"], None, "reviewer",
             150),
            (gkey, "paper", "autopilot", "XAUTUSD", "sell", "close", None, "A",
             "Worked as planned: the trail kept +1.7R of a +2.2R move.",
             "- best +2.2R, worst -0.3R\n- the trail locked the gain when price turned",
             "none: repeat this", ["with_trend", "let_winner_run"], 1.71, "reviewer", 100),
            (gkey, "paper", "autopilot", "XAUTUSD", "sell", "question",
             "Why not hold for 2.5R?", None, None,
             "Price stalled at the 30m demand zone; the trail exited on the first higher low.",
             None, [], None, "user:e2e", 90),
            (None, None, None, "BTCUSD", None, "question", "market read?", None, None,
             "Bias down below 50,600; watch the 49,900 demand zone.", None, [], None,
             "mattermost:e2e", 60),
        ],
    )  # fmt: skip
    await pool.execute(
        "INSERT INTO improvement_digests (days, trades, tally, changes, text, model)"
        " VALUES (7, 12, '{}'::jsonb, $1::jsonb, $2, 'e2e')",
        jsonx.dumps({
            "summary": "Trend retests pay +0.6R a trade; counter-trend reversals lost 4R.",
            "changes": [{"what": "Skip reversal setups until 30 trades prove them",
                         "why": "5 of 6 lost, -4.1R", "where": "Claude's ideas"}],
            "keep": "Trailing winners from +1.5R.",
        }).decode(),
        "Trend retests pay +0.6R a trade; counter-trend reversals lost 4R.",
    )  # fmt: skip
    # market journal: graded check-ins (a hit with the trend, misses against it) and one open
    answers = {
        "now": "Buyers held the POC after the London open.",
        "levels": "Support 49,900; resistance 50,300.",
        "risk": "A close under 49,900 flips it.",
        "trades": "No open trades.",
        "learn": "Calls against the 4h trend keep missing: with it.",
    }
    for ago, bias, trend, conf, tgt, inv, out, note in (
        (240, "down", "up", "high", 49_700, 50_150, "miss", "invalid 50150 reached at 06:41 UTC"),
        (200, "down", "up", "medium", 49_750, 50_200, "miss", "invalid 50200 reached"),
        (160, "down", "up", "low", 49_800, 50_250, "miss", "invalid 50250 reached"),
        (120, "up", "up", "medium", 50_300, 49_900, "hit", "target 50300 reached at 08:12 UTC"),
        (5, "up", "up", "medium", 50_400, 50_050, None, None),
    ):  # fmt: skip
        await pool.execute(
            "INSERT INTO market_checkins (symbol, created_at, price, trend_4h, headline, answers,"
            " bias, confidence, target, invalid, horizon_min, watch, model, outcome,"
            " outcome_note) VALUES ('BTCUSD', now() - make_interval(mins => $1), 50000, $2,"
            " $3, $4::jsonb, $5, $6, $7, $8, 60, 'a close back under 50,000', 'e2e', $9, $10)",
            ago, trend, f"Bitcoin {bias} call: buyers held the POC" if bias == "up"
            else "Bitcoin down call: sellers at the VAH", jsonx.dumps(answers).decode(), bias,
            conf, tgt, inv, out, note,
        )  # fmt: skip
    await seed_jarvis(pool)
    await seed_review(pool)
    await seed_desk(pool)
    await seed_learning(pool)
    settings = Settings()
    _, secret = await AuthStore(pool, settings).create_user(USER)
    return secret


JARVIS_ANSWER = (
    "**What happened:** OB bands lost 4 bitcoin trades in a row (-4.1R) this morning.\n"
    "**What it means:** 3 of the 4 were trend pullbacks at a level that had already been"
    " tested twice; the replay agrees (31 trades, -0.21R each).\n"
    "**What I did:** paused OB bands and remembered the pattern.\n"
    "**For you:** consider skipping pullbacks at a third test of a level."
)


async def seed_review(pool: asyncpg.Pool) -> None:
    """One change of the paper tuner for the Weekly review page."""
    evidence = {
        "title": "OB bands: trailing stop (ATR) 12 -> 10",
        "why": "Last 180 days: +0.31R per trade vs +0.22R now (44 vs 41 trades); better in both"
        " halves (+0.25 / +0.37 vs +0.18 / +0.26); drawdown 4.8% vs 5.1%."
        " Past results, after fees; one setting at a time.",
        "best": {"knob": "trail_atr", "from": 12.0, "to": 10.0},
    }
    await pool.execute(
        "INSERT INTO paper_tuning_log (strategy, ts, before, after, evidence)"
        " SELECT name, now() - interval '1 day', paper_params || '{\"trail_atr\": 12}'::jsonb,"
        " paper_params, $1::jsonb FROM strategies WHERE name = 'ob_bands'",
        jsonx.dumps(evidence).decode(),
    )
    # the last nightly test, and a live setting the owner saved (Bot -> Overview)
    await pool.execute(
        "INSERT INTO paper_tuning_runs (day, ts, status, results) VALUES (current_date, now() -"
        " interval '5 hours', 'done', $1::jsonb) ON CONFLICT DO NOTHING",
        jsonx.dumps([{"strategy": "ob_bands", "verdict": "keep", "change": None,
                      "note": "no setting beat the paper ones in both halves (+0.31R now)"},
                     {"strategy": "ob_zones_7m", "verdict": "too_few", "change": None,
                      "note": "only 9 trades in 180 days"}]).decode(),
    )  # fmt: skip
    await pool.execute(
        "INSERT INTO audit_log (ts, actor, action, target, details) VALUES (now() - interval"
        " '3 days', 'user:owner', 'api.strategy_params', 'ob_zones_7m', $1::jsonb)",
        jsonx.dumps({"before": {"trail_atr": 10}, "after": {"trail_atr": 12}}).decode(),
    )
    await pool.execute(
        "UPDATE strategies SET params = params || '{\"trail_atr\": 12}'::jsonb, paper_updated_at ="
        " now() - interval '3 days' WHERE name = 'ob_zones_7m'"
    )


def today_s(ago_min: float, now: datetime | None = None) -> float:
    """`ago_min` minutes (at most 96) as seconds back that never reach into yesterday (UTC): the
    screen counts today's thoughts, so just after midnight they all move closer to now."""
    now = now or datetime.now(UTC)
    since = (now - now.replace(hour=0, minute=0, second=0, microsecond=0)).total_seconds()
    return min(ago_min * 60, since * ago_min / 96)


async def seed_jarvis(pool: asyncpg.Pool) -> None:
    """Jarvis: a finished thought with its steps, your question, a running one, memory."""

    async def task(ago, origin, kind, title, model, status, rounds, cost, answer):
        return await pool.fetchval(
            "INSERT INTO jarvis_tasks (created_at, origin, trigger_kind, title, prompt, model,"
            " status, rounds, cost_usd, answer, started_at, finished_at) VALUES"
            " (now() - make_interval(secs => $1), $2, $3, $4, 'p', $5, $6, $7, $8, $9,"
            " now() - make_interval(secs => $1),"
            " CASE WHEN $6 = 'done' THEN now() - make_interval(secs => $1) + interval '40 s' END)"
            " RETURNING id",
            today_s(ago), origin, kind, title, model, status, rounds, cost, answer,
        )  # fmt: skip

    t1 = await task(95, "event", "loss_streak", "Losing streak: OB bands BTCUSD 4 losses in a"
                    " row", "claude-opus-5-5", "done", 4, 0.042, JARVIS_ANSWER)  # fmt: skip
    t2 = await task(40, "owner", "ask", "You asked: How is gold doing today?", "claude-opus-5-5",
                    "done", 2, 0.018, "**What happened:** gold is ranging under 2,650.\n"
                    "**What I did:** Nothing; the book is flat.")  # fmt: skip
    t3 = await task(1, "event", "market_btc.move", "Market: BTCUSD moved 1.6% in 15 min",
                    "claude-sonnet-5-5", "running", 1, 0.004, None)  # fmt: skip
    steps = [
        (t1, 95, "trigger", "Losing streak: OB bands BTCUSD 4 losses in a row", None, 0),
        (t1, 95, "think", "Checking the book and the last trades first.", {"text": "Check"},
         0.009),
        (t1, 95, "tool", "bots({}) -> Bots: OB bands on, today -4.10R ...",
         {"tool": "bots", "tier": "read", "input": {}, "result": "Bots: OB bands on ..."}, 0),
        (t1, 94, "tool", 'trades({"symbol": "BTCUSD"}) -> 6 closed trades in 3 days; 2 won',
         {"tool": "trades", "tier": "read", "input": {"symbol": "BTCUSD"},
          "result": "6 closed trades in 3 days; 2 won; total -2.10R."}, 0),
        (t1, 94, "think", "3 of 4 stops were pullbacks at a level tested twice before.",
         {"text": "pattern"}, 0.012),
        (t1, 94, "act", 'remember({"kind": "pattern", ...}) -> Remembered as #1',
         {"tool": "remember", "tier": "safe", "input": {"kind": "pattern"}, "result": "#1"}, 0),
        (t1, 94, "act", 'pause_strategy({"strategy": "ob_bands"}) -> Paused ob_bands',
         {"tool": "pause_strategy", "tier": "safe", "input": {"strategy": "ob_bands"},
          "result": "Paused ob_bands (no new trades)."}, 0),
        (t1, 94, "answer", "What happened: OB bands lost 4 trades in a row ...",
         {"text": JARVIS_ANSWER}, 0.021),
        (None, 60, "skip", "Cooling down (trade_lost): Trade closed: JARVIS PAPER XAUTUSD"
         " stop: -1R", None, 0),
        (t2, 40, "trigger", "You asked: How is gold doing today?", None, 0),
        (t2, 40, "tool", 'journal({"symbol": "XAUTUSD"}) -> 40% hit rate · 5 calls',
         {"tool": "journal", "tier": "read", "input": {"symbol": "XAUTUSD"}, "result": "..."}, 0),
        (t2, 39, "answer", "What happened: gold is ranging under 2,650.", {"text": "gold"}, 0.018),
        (t3, 1, "trigger", "Market: BTCUSD moved 1.6% in 15 min", None, 0),
        (t3, 1, "tool", 'market({"symbol": "BTCUSD"}) -> BTCUSD 50,210 · 4h trend up',
         {"tool": "market", "tier": "read", "input": {"symbol": "BTCUSD"}, "result": "..."}, 0.004),
    ]  # fmt: skip
    for tid, ago, kind, title, detail, cost in steps:
        await pool.execute(
            "INSERT INTO jarvis_steps (task_id, ts, kind, title, detail, cost_usd) VALUES"
            " ($1, now() - make_interval(secs => $2), $3, $4, $5::jsonb, $6)",
            tid, today_s(ago), kind, title, jsonx.dumps(detail).decode() if detail else None, cost,
        )  # fmt: skip
    sells = {"expect": "loses", "symbol": "BTCUSD", "side": "sell", "hour_from": 0, "hour_to": 3}
    pull = {"expect": "loses", "symbol": "BTCUSD", "setup": "pullback"}
    for kind, sym, text, conf, check, n, agree in (
        ("rule", "BTCUSD", "BTC sells in the Asia hours lose", 0.83, sells, 22, 19),
        ("pattern", "BTCUSD", "Pullbacks at a level tested twice before keep failing"
         " (3 of 4 stops)", 0.6, pull, 8, 5),
        ("mistake", "XAUTUSD", "Called gold up into the London open twice; both missed", 0.5,
         None, 0, 0),
        ("note", None, "Owner prefers BTC risk to stay at $5 a trade while paper", 0.5, None, 0, 0),
    ):  # fmt: skip
        await pool.execute(
            "INSERT INTO jarvis_memory (kind, symbol, text, confidence, task_id, check_spec,"
            " samples, agree) VALUES ($1, $2, $3, $4, $5, $6::jsonb, $7, $8)",
            kind, sym, text, conf, t1, jsonx.dumps(check).decode() if check else None, n, agree,
        )  # fmt: skip
    # phase 3: changes it made (one undoable, linked from the feed), a proposal, a build idea
    await pool.execute(
        "INSERT INTO alert_trust (source, trusted, why, updated_by) VALUES ('signal.smc', false,"
        " 'wrong 14 of 20', 'jarvis') ON CONFLICT (source) DO UPDATE SET trusted = false"
    )
    cid = await pool.fetchval(
        "INSERT INTO jarvis_changes (ts, task_id, tool, symbol, summary, before, after) VALUES"
        " (now() - interval '94 minutes', $1, 'doubt_alert_kind', 'signal.smc',"
        " 'smart money alerts say WAIT until their calls are right again (wrong 14 of 20)',"
        " '{\"trusted\": true}', '{\"trusted\": false}') RETURNING id", t1,
    )  # fmt: skip
    await pool.execute(
        "INSERT INTO jarvis_changes (ts, task_id, tool, symbol, summary, before, after, undone_at,"
        " undone_by) VALUES (now() - interval '3 hours', NULL, 'risk_limits', NULL,"
        " 'stricter guards: bad hours warn -> block (3 losses)', '{}', '{}', now()"
        " - interval '2 hours', 'user:vijay')"
    )
    await pool.execute(
        "INSERT INTO jarvis_steps (task_id, ts, kind, title, detail) VALUES ($1, now() -"
        " make_interval(secs => $3), 'act', 'doubt_alert_kind({\"kind\": \"signal.smc\"}) -> Smart"
        " money alerts say WAIT', $2::jsonb)",
        t1, jsonx.dumps({"tool": "doubt_alert_kind", "tier": "safe", "change": cid}).decode(),
        today_s(94),
    )  # fmt: skip
    await pool.execute(
        "INSERT INTO jarvis_proposals (task_id, kind, symbol, args, title, why, evidence) VALUES"
        " ($1, 'risk_limits', '', '{\"changes\": {\"bad_hours_mode\": \"warn\"}}',"
        " 'Looser guard: warn in your losing hours, do not block',"
        " 'The block in your losing hours stopped 9 trades this month; 6 of them won.',"
        " '9 trades stopped, +4.2R missed')", t1,
    )  # fmt: skip
    await pool.execute(
        "INSERT INTO jarvis_ideas (task_id, title, why, evidence) VALUES ($1,"
        " 'Skip pullbacks at a level tested twice', 'They lost 3 of 4 times this week',"
        " 'trades 41, 44, 47')", t1,
    )  # fmt: skip
    # the backtest lab: yesterday's "backtest everything" run
    keys = ("strategy", "label", "symbol", "trades", "avg_r", "win_rate", "pf", "total_r",
            "max_dd_r", "h1", "h2", "verdict")  # fmt: skip
    lab_rows = [
        dict(zip(keys, r, strict=True))
        for r in (
            ("ob_zones_7m", "OB zones (7m, trailing)", "BTCUSD", 142, 0.21, 41.0, 1.52, 29.8,
             6.1, 0.18, 0.24, "promising"),
            ("ob_bands", "OB bands", "XAUTUSD", 61, 0.06, 36.1, 1.11, 3.7, 8.4, 0.12, -0.01,
             "not proven"),
            ("confluence_wide", "Confluence with room", "BTCUSD", 12,
             0.4, 50.0, 1.9, 4.8, 2.0, 0.5, 0.3, "too few trades"),
            ("frvp_poc", "FRVP POC retest (2R)", "XAUTUSD", 310, -0.22, 21.0, 0.7, -68.2, 74.0,
             -0.2, -0.24, "losing"),
        )
    ]  # fmt: skip
    await pool.execute(
        "INSERT INTO jarvis_backtests (created_at, created_by, source, days, symbols, status,"
        " started_at, finished_at, rows, summary) VALUES (now() - interval '1 day',"
        " 'agent:jarvis', 'bybit', 730, ARRAY['BTCUSD', 'XAUTUSD'], 'done', now() - interval"
        " '1 day', now() - interval '1 day', $1::jsonb, $2)",
        jsonx.dumps(lab_rows).decode(),
        "Backtest #1: 14 strategy runs on 2 years of Bybit history, R per trade after fees."
        " Promising (1): OB zones (7m, trailing) on BTCUSD +0.21R over 142 trades, PF 1.52.",
    )
    # the deploy flow: one change Claude wrote and CI passed (ready to merge), one drafted
    await pool.execute(
        "INSERT INTO jarvis_code_changes (created_by, title, request, status, issue_number,"
        " pr_number, branch, head_sha, ci, files, message, sent_by) VALUES ('agent:jarvis',"
        " 'Gold session shading', 'Shade London and New York on the XAUT chart.', 'ready', 41,"
        " 101, 'claude/issue-41-1', $1, 'success', $2::jsonb, $3, 'user:owner')",
        "a" * 40,
        jsonx.dumps([{"file": "web/src/components/Chart.tsx", "additions": 42, "deletions": 3},
                      {"file": "CHANGELOG.md", "additions": 2, "deletions": 0}]).decode(),
        "Tests passed. 2 files (+44 -3): web/src/components/Chart.tsx, CHANGELOG.md",
    )  # fmt: skip
    await pool.execute(
        "INSERT INTO jarvis_code_changes (created_by, title, request, message) VALUES"
        " ('agent:jarvis', 'Spoken fills', 'Say each fill aloud on the Jarvis screen.',"
        " 'Waiting for the owner to send it to Claude.')"
    )
    # its check of a position the owner opened by hand (yesterday's thought, answered just now:
    # the app's heads-up card reads it out)
    await pool.execute(
        "INSERT INTO jarvis_tasks (created_at, origin, trigger_kind, title, prompt, model,"
        " status, rounds, answer, started_at, finished_at) VALUES (now() - interval '1 day',"
        " 'event', 'position_BTCUSD', 'Your position: Position opened: BTCUSD long 10', 'p',"
        " 'claude-opus-5-5', 'done', 2, 'No stop on this bitcoin long. Put one under 49,400.',"
        " now() - interval '1 day', now())"
    )
    # its own paper book: two closed trades and one open, and graded second opinions
    for sym, side, entry, stop, tp, setup, why, r, hours in (
        (
            "XAUTUSD",
            "buy",
            3990,
            3978,
            4014,
            "key_level_bounce",
            "Held the 3,990 level for the third time with London buying",
            2.0,
            30,
        ),
        (
            "BTCUSD",
            "sell",
            50600,
            50900,
            50150,
            "key_level_break",
            "Broke 50,650 support on volume; retest failed",
            -1.04,
            20,
        ),
        (
            "BTCUSD",
            "buy",
            50210,
            49900,
            50700,
            "trend_pullback",
            "Pullback to the 4h rising average in an uptrend",
            None,
            1,
        ),
    ):
        tid = await pool.fetchval(
            "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
            " take_profit, risk_usd, setup_id, opened_at, closed_at, result, r_mult, context)"
            " VALUES ('paper', 'jarvis', $1, $2, 10, $3, $4, $5, 5, $6,"
            " now() - make_interval(hours => $7), CASE WHEN $8::numeric IS NOT NULL THEN"
            " now() - make_interval(hours => $7 - 2) END, CASE WHEN $8::numeric > 0 THEN 'tp'"
            " WHEN $8::numeric < 0 THEN 'sl' END, $8, $9::jsonb) RETURNING id",
            sym, side, entry, stop, tp, f"jarvis:e2e:{hours}", hours, r,
            jsonx.dumps({"setup": setup, "reason": why}).decode(),
        )  # fmt: skip
        if r is not None:
            await pool.execute(
                "INSERT INTO jarvis_verdicts (trade_id, symbol, strategy, verdict)"
                " VALUES ($1, $2, 'ob_bands', $3)", tid, sym, "AGREE" if r > 0 else "DISAGREE",
            )  # fmt: skip


async def seed_learning(pool: asyncpg.Pool) -> None:
    """Graded alerts for Bot -> Ideas, "What the alerts learned", and one lesson on, one tested."""
    from engine.analysis import alertlearn, scoreboard

    n = 0
    for kind, sym, results in (
        ("signal.confluence", "BTCUSD", [1.8, -1.1, -1.1, 1.8, -1.1] * 5),
        ("signal.frvp", "XAUTUSD", [-1.3, -1.3, -1.3, 1.6, -1.3] * 5),
        ("signal.strong", "BTCUSD", [-1.1, 3.4, -1.1, -0.4]),
    ):
        for i, r in enumerate(results):
            word = "WAIT" if i % 6 == 5 else "BUY"
            await pool.execute(
                "INSERT INTO market_calls (created_at, graded_at, source, alert_id, symbol, call,"
                " idea_side, entry, stop, target, agree, against, frames, confidence, outcome, r,"
                " exits) VALUES (now() - make_interval(hours => $1), now() - make_interval(hours =>"
                " $1 - 5), $2, $3, $4, $5, 'buy', 100, 99, 102, 3, 1, 4, 'high', $6, $7,"
                " $8::jsonb)",
                24 * (30 - i), kind, f"learn-{n}", sym, word, "target" if r > 0 else "stop", r,
                "{}" if kind == "signal.strong" else None,
            )  # fmt: skip
            n += 1
    await alertlearn.run(pool)
    # the chart's Strong layer: a STRONG buy that runs, one held back, a finished calm-month trade
    for mins, side, px, review in ((150, "sell", 50100, "hold: price is stretched"),
                                   (40, "buy", 50000, "send: trend and level agree")):  # fmt: skip
        d = 1 if side == "buy" else -1
        await pool.execute(
            "INSERT INTO market_calls (created_at, source, alert_id, symbol, call, idea_side,"
            " entry, stop, target, agree, against, frames, confidence, review, exits) VALUES (now()"
            " - make_interval(mins => $1), 'signal.strong', $2, 'BTCUSD', $3, $4, $5, $6, $5, 3, 0,"
            " 4, 'high', $7, $8::jsonb)",
            mins, f"strong-{mins}", "BUY" if d > 0 else "SELL", side, px, px - d * 300, review,
            json.dumps({"stop0": str(px - d * 300), "atr": "200", "mult": 5, "after_r": 1}),
        )  # fmt: skip
    await pool.execute(
        "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss, take_profit,"
        " risk_usd, setup_id, opened_at, filled_at, closed_at, exit_price, result, r_mult, pnl_usd,"
        " trail) VALUES ('paper', 'conviction_calm', 'BTCUSD', 'buy', 20, 49900, 50050, 499000, 5,"
        " 'e2e-calm', now() - interval '200 min', now() - interval '200 min', now() - interval"
        ' \'100 min\', 50050, \'trail\', 0.5, 2.5, \'{"stop0": "49600", "atr": "200"}\')'
    )
    await pool.execute("DELETE FROM exit_ideas")  # the exit scoreboard: 24 replayed ideas
    for i in range(24):
        runs = {
            k: [0, 0, 0, 1, round((-1.0, 0.6, -0.4, 1.9)[i % 4] * (0.8 + 0.2 * x["trail"]), 3)]
            for k, x in scoreboard.versions().items()
        }
        await pool.execute(
            "INSERT INTO exit_ideas (strategy, symbol, key, side, entry, exits, at, runs, upto,"
            " done) VALUES ('confluence_wide', 'BTCUSD', $1, 'buy', 60000,"
            " '{\"stop0\": \"59000\", \"atr\": \"1000\", \"mult\": 1}', now() - $2::int *"
            " interval '1 day', $3::jsonb, now() + interval '1 day', $4)",
            f"e2e{i}", i + 1, json.dumps(runs), i > 3,
        )  # fmt: skip
    await pool.execute(  # the self-improvement engine (off): one change it dropped earlier
        "INSERT INTO evolve_trials (strategy, kind, before, after, status, note, decided_at)"
        " VALUES ('confluence_wide', 'stop+', '{}', '{\"trail\": 1, \"start\": 1, \"be\": 0,"
        ' "flip": 0, "stop": 1.5}\', \'dropped\','
        " 'not clearly better: +0.02R a trade over 40 new trades', now() - interval '9 days')"
    )
    await pool.execute(
        "INSERT INTO alert_lessons (title, why, rule, rule_key, status, note) VALUES"
        ' (\'Skip gold buys in the Asian night\', \'Thin market\', \'{"mode": "skip", "symbol":'
        ' "XAUTUSD", "side": "buy", "hours_utc": [1, 2]}\', \'a\', \'on\','
        " 'such calls lost -0.41R a trade over 17 later trades'),"
        " ('Only with 3 timeframes agreeing', 'Trend', '{\"mode\": \"only\", \"min_agree\": 3}',"
        " 'b', 'testing', '6 of 15 later trades')"
    )


async def seed_desk(pool: asyncpg.Pool) -> None:
    """Claude's idea desk: one idea on paper, two that did not make it."""
    from engine.analysis import ideadesk
    from engine.strategies import rules

    rid = await pool.fetchval(
        "INSERT INTO desk_runs (created_by, night, status, note, created_at) VALUES"
        " ('agent:claude', '2026-12-25', 'done', '3 ideas tested, 1 passed, now on paper: #1. BTC"
        " is resting under its falling 4h average after the drop of early December.',"
        " now() - interval '5 hours') RETURNING id"
    )
    trail = dict.fromkeys(rules.EXITS, 0) | {"stop_atr": 1.5, "trail_atr": 5, "trail_after_r": 1}
    older = {"n": 61, "avg_r": 0.391, "total_r": 23.9, "wins": 20, "t": 1.4}
    exam = {"n": 18, "avg_r": 0.407, "total_r": 7.3, "wins": 6, "t": 0.6}
    for title, why, when, status, note in (
        ("EMA 10 retest in a trend", "In a strong trend buyers wait for a dip to the average.",
         [{"is": "touch_ema", "n": 10}, {"is": "trend_1d"}, {"is": "trend_4h"}], "waiting",
         "held on older and recent prices"),
        ("First close past yesterday", "Many watch yesterday's high.", [{"is": "day_break"}],
         "failed", "did not hold in the last 180 days"),
        ("Loud fade", "A rush tends to snap back.",
         [{"is": "expansion", "x": 1.6}, {"is": "stretched", "n": 20, "x": 2.5}], "few",
         "only 9 trades on older prices (needs 50)"),
    ):  # fmt: skip
        spec = rules.check({"symbol": "BTCUSD", "tf": 240, "side": "both", "when": when, **trail})
        await pool.execute(
            "INSERT INTO desk_ideas (created_by, run_id, symbol, title, why, spec, key, status,"
            " test, note) VALUES ('agent:claude', $1, 'BTCUSD', $2, $3, $4::jsonb, $5, $6,"
            " $7::jsonb, $8)",
            rid, title, why, jsonx.dumps(spec).decode(), rules.same(spec), status,
            jsonx.dumps({"older": older, "exam": exam, "halves": [0.33, 0.45], "older_days": 505,
                         "exam_days": 180}).decode(), note,
        )  # fmt: skip
    await ideadesk.fill_slots(pool)
    # a paper record long enough for the "sure it is not luck" line
    name = await pool.fetchval("SELECT name FROM strategies WHERE name LIKE 'ai_idea_%' LIMIT 1")
    for k, r in enumerate([1.8, -1.0, 0.6, -1.0] * 3):
        await pool.execute(
            "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
            " take_profit, risk_usd, setup_id, result, r_mult, opened_at, closed_at) VALUES"
            " ('paper', $1, 'BTCUSD', 'buy', 1, 100, 99, 102, 1, $2, 'sl', $3,"
            " now() - interval '40 days', now() - interval '39 days')",
            name, f"desk-{k}", r,
        )  # fmt: skip


async def jarvis_heartbeat(pool: asyncpg.Pool, bus: RedisBus) -> None:
    """The jarvis agent is not run in e2e: report it thinking about the running thought."""
    tid = await pool.fetchval("SELECT id FROM jarvis_tasks WHERE status = 'running' LIMIT 1")
    while True:
        await bus.heartbeat("jarvis", {"agent": "jarvis", "state": "reading", "task": tid,
                                       "title": "Market: BTCUSD moved 1.6% in 15 min",
                                       "tool": "key_levels", "round": 2}, ttl_s=10)  # fmt: skip
        await asyncio.sleep(3)


def e2e_router(pool: asyncpg.Pool, secret: str) -> APIRouter:
    r = APIRouter(prefix="/__e2e__", include_in_schema=False)

    @r.get("/totp")
    async def totp() -> dict[str, str]:
        """A code that has not been used yet (single-use per 30 s step otherwise)."""
        await pool.execute("UPDATE users SET totp_last_step = 0")
        return {"user": USER, "code": pyotp.TOTP(secret).now()}

    @r.post("/expire-stepup")
    async def expire_stepup() -> dict[str, bool]:
        await pool.execute("UPDATE sessions SET stepup_at = now() - interval '1 hour'")
        return {"ok": True}

    return r


async def main() -> None:
    pg_dsn = os.environ["DELTA_TEST_PG_DSN"]
    redis_url = os.environ["DELTA_TEST_REDIS_URL"]
    port = int(os.environ.get("E2E_PORT", "8765"))
    db = f"delta_e2e_{uuid.uuid4().hex[:10]}"
    admin = await asyncpg.connect(pg_dsn)
    await admin.execute(f'CREATE DATABASE "{db}"')
    base, _, _ = pg_dsn.rpartition("/")
    pool = await connect_pool(f"{base}/{db}", max_size=20)
    bus = RedisBus.from_url(redis_url, prefix=f"e2e{uuid.uuid4().hex[:8]}:")
    tasks: list[asyncio.Task[Any]] = []
    try:
        await migrate(pool)
        await bots_on(pool)
        secret = await seed(pool)
        fake = FeedFake()
        for sym in ("BTCUSD", "ETHUSD"):  # live prices continue from the seeded history
            last = await pool.fetchval(
                "SELECT close FROM candles WHERE symbol = $1 ORDER BY ts DESC LIMIT 1", sym
            )
            if last is not None:
                fake.marks[sym] = Decimal(last)
        trade_c = DeltaClient(
            "https://fake", DeltaCredentials(KeyKind.TRADE, "t", "t"), transport=fake
        )
        read_c = DeltaClient(
            "https://fake", DeltaCredentials(KeyKind.READ, "r", "r"), transport=fake
        )
        pc = ProductCache()
        pc.load(list(fake.products.values()))
        agents = [
            RiskAgent(pool, bus, None, products=pc, health_interval_s=1),
            ExecutionAgent(
                pool, bus, trade_c, products=pc, lookup_delay_s=0.05, health_interval_s=1
            ),
            ReconciliationAgent(pool, bus, read_c, interval_s=0.5, health_interval_s=1),
        ]
        tasks = [asyncio.create_task(a.run()) for a in agents]
        tasks.append(asyncio.create_task(market_feed(pool, bus, fake)))
        tasks.append(asyncio.create_task(jarvis_heartbeat(pool, bus)))

        settings = Settings(
            api_origin=f"http://localhost:{port}",
            api_rp_id="localhost",
            api_cookie_secure=True,  # Chromium accepts Secure cookies on http://localhost
            api_stepup_order_notional=2000.0,
            api_order_rate_per_min=60,
            web_dist_dir=str(REPO / "web" / "dist"),
            vapid_public_key=vapid_keys()[1],  # throwaway pair: lets the UI offer Web Push
            webhook_allowed_ips="127.0.0.1",  # the test posts as "TradingView" locally
        )
        app: FastAPI = create_app(settings, pool=pool, bus=bus)
        app.include_router(e2e_router(pool, secret))

        async with app.router.lifespan_context(app):
            server = uvicorn.Server(
                uvicorn.Config(
                    app, host="127.0.0.1", port=port, log_level="warning", lifespan="off"
                )
            )
            print(f"e2e server on http://localhost:{port}/app/ (db {db})", flush=True)
            await server.serve()
        for a in agents:
            a.stop()
    finally:
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        keys = await bus.redis.keys(bus.prefix + "*")
        if keys:
            await bus.redis.delete(*keys)
        await bus.aclose()
        await pool.close()
        await admin.execute(f'DROP DATABASE "{db}" WITH (FORCE)')
        await admin.close()


if __name__ == "__main__":
    asyncio.run(main())
