"""Prometheus exporter for TradeArena (GO_LIVE_PLAN step 4b). No Delta keys, read-only.

Serves /metrics on the compose network only (port 9200, never published). Every number and
true/false in each agent's heartbeat (`health:<agent>` in Redis: reconnects, errors, repaired
candles, dead-man state, ...) becomes `tradearena_agent_stat{agent,key}`; trading state
(positions, PnL, wallet, kill switch, order intents, fills, feed freshness, deploys) comes from
Postgres on each scrape.
"""

from __future__ import annotations

import json
import logging
import math
import re
import time
from collections.abc import Awaitable, Callable, Iterable
from typing import Any

from engine.common.bus import RedisBus
from engine.common.trading.streams import ALERTS

log = logging.getLogger("metrics")
AGENTS = [
    "market_data",
    "risk",
    "execution",
    "reconciliation",
    "strategy_runner",
    "alerts",
    "news",
    "setups",
    "autopilot",
    "reviewer",
    "jarvis",
]


def _esc(v: str) -> str:
    return v.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


class Metrics:
    """Collects samples and renders the Prometheus text exposition format."""

    def __init__(self) -> None:
        self._meta: dict[str, tuple[str, str]] = {}
        self._samples: dict[str, list[tuple[dict[str, str], float]]] = {}

    def add(
        self, name: str, value: Any, help_: str = "", kind: str = "gauge", **labels: Any
    ) -> None:
        if isinstance(value, bool):
            value = 1.0 if value else 0.0
        try:
            v = float(value)
        except (TypeError, ValueError):
            return
        if math.isnan(v):
            return
        self._meta.setdefault(name, (help_ or name, kind))
        self._samples.setdefault(name, []).append(({k: str(x) for k, x in labels.items()}, v))

    def render(self) -> str:
        out = []
        for name, samples in self._samples.items():
            help_, kind = self._meta[name]
            out += [f"# HELP {name} {help_}", f"# TYPE {name} {kind}"]
            for labels, v in samples:
                lab = ",".join(f'{k}="{_esc(x)}"' for k, x in sorted(labels.items()))
                out.append(f"{name}{{{lab}}} {v!r}" if lab else f"{name} {v!r}")
        return "\n".join(out) + "\n"


def flatten(d: dict[str, Any], prefix: str = "") -> Iterable[tuple[str, float]]:
    """Numbers and booleans of a heartbeat, nested keys joined with '.'."""
    for k, v in d.items():
        key = re.sub(r"[^\w.:-]", "_", f"{prefix}{k}")[:80]
        if isinstance(v, bool):
            yield key, 1.0 if v else 0.0
        elif isinstance(v, int | float) and not isinstance(v, bool):
            yield key, float(v)
        elif isinstance(v, dict):
            yield from flatten(v, key + ".")
        elif isinstance(v, list):
            yield key + ".count", float(len(v))


async def agent_metrics(m: Metrics, bus: RedisBus, now: float | None = None) -> None:
    now = time.time() if now is None else now
    for agent in AGENTS:
        h = await bus.health(agent)
        m.add(
            "tradearena_agent_up", h is not None, "1 if the agent's heartbeat is fresh", agent=agent
        )
        if not h:
            continue
        if isinstance(h.get("ts"), int | float):
            m.add(
                "tradearena_agent_heartbeat_age_seconds",
                now - h["ts"],
                "Seconds since the agent's last heartbeat",
                agent=agent,
            )
        for key, v in flatten(h):
            if key != "ts":
                m.add(
                    "tradearena_agent_stat",
                    v,
                    "Numbers from the agent's heartbeat",
                    agent=agent,
                    key=key,
                )


async def db_metrics(m: Metrics, pool: Any) -> None:
    k = await pool.fetchrow("SELECT active FROM kill_switch WHERE id = 1")
    m.add("tradearena_kill_switch_active", bool(k and k["active"]), "1 while the kill switch is on")
    for r in await pool.fetch(
        "SELECT symbol, size, unrealized_pnl, realized_pnl, margin FROM positions"
    ):
        s = r["symbol"]
        m.add("tradearena_position_size", r["size"], "Contracts, <0 short", symbol=s)
        m.add("tradearena_position_unrealized_pnl", r["unrealized_pnl"], "", symbol=s)
        m.add("tradearena_position_realized_pnl", r["realized_pnl"], "", symbol=s)
        m.add("tradearena_position_margin", r["margin"], "", symbol=s)
    for r in await pool.fetch(
        "SELECT DISTINCT ON (asset) asset, balance, available, equity, unrealized_pnl"
        " FROM wallet_snapshots WHERE ts > now() - interval '1 day' ORDER BY asset, ts DESC"
    ):
        for col in ("balance", "available", "equity", "unrealized_pnl"):
            m.add(f"tradearena_wallet_{col}", r[col], "Latest wallet snapshot", asset=r["asset"])
    for r in await pool.fetch("SELECT status, count(*) AS n FROM order_intents GROUP BY status"):
        m.add("tradearena_order_intents", r["n"], "Order intents by status", status=r["status"])
    for r in await pool.fetch("SELECT origin, count(*) AS n FROM fills GROUP BY origin"):
        m.add("tradearena_fills", r["n"], "Fills by origin", origin=r["origin"] or "unknown")
    for table in ("mark_prices", "ticks"):
        age = await pool.fetchval(
            f"SELECT extract(epoch FROM now() - max(ts)) FROM {table}"  # noqa: S608 - fixed names
            " WHERE ts > now() - interval '1 day'"
        )
        m.add(
            "tradearena_feed_age_seconds",
            age if age is not None else 86400,
            "Seconds since the newest row (86400 when none today)",
            table=table,
        )
    for r in await pool.fetch(
        "SELECT severity, count(*) AS n FROM alert_log WHERE ts > now() - interval '1 hour'"
        " GROUP BY severity"
    ):
        m.add(
            "tradearena_alerts_last_hour",
            r["n"],
            "Alerts sent in the last hour",
            severity=r["severity"] or "unknown",
        )
    d = await pool.fetchrow(
        "SELECT jsonb_array_length(pending) AS pending,"
        " extract(epoch FROM now() - checked_at) AS age FROM deploy_state WHERE id = 1"
    )
    if d:
        m.add("tradearena_deploy_pending_commits", d["pending"], "Commits on main not deployed")
        m.add("tradearena_deployer_age_seconds", d["age"], "Seconds since the deployer reported")


async def collect(pool: Any, bus: RedisBus) -> str:
    m = Metrics()
    t0 = time.monotonic()
    ok = True
    try:
        await agent_metrics(m, bus)
        await db_metrics(m, pool)
    except Exception:  # a scrape must still answer: report the failure as a metric
        log.exception("metrics collection failed")
        ok = False
    m.add("tradearena_exporter_ok", ok, "1 if the last collection worked")
    m.add("tradearena_exporter_seconds", time.monotonic() - t0, "Collection time")
    return m.render()


class AlertBridge:
    """Forward Prometheus alerts (infra/monitoring/rules.yml) to the ALERTS stream, so they go
    out through the Alert agent's channels (ntfy, Mattermost, web push) and land in alert_log.
    Polls Prometheus' /api/v1/alerts; publishes `monitor.firing` / `monitor.resolved`."""

    def __init__(self, bus: RedisBus, fetch: Callable[[], Awaitable[list[dict[str, Any]]]]) -> None:
        self.bus = bus
        self.fetch = fetch
        self.firing: dict[str, dict[str, Any]] = {}

    @staticmethod
    def key(a: dict[str, Any]) -> str:
        return json.dumps(a.get("labels") or {}, sort_keys=True)

    async def poll(self) -> None:
        now = {self.key(a): a for a in await self.fetch() if a.get("state") == "firing"}
        for k, a in now.items():
            if k not in self.firing:
                await self._publish("monitor.firing", a)
        for k, a in self.firing.items():
            if k not in now:
                await self._publish("monitor.resolved", a)
        self.firing = now

    async def _publish(self, kind: str, a: dict[str, Any]) -> None:
        labels = a.get("labels") or {}
        ann = a.get("annotations") or {}
        name = str(labels.get("alertname") or "alert")
        resolved = kind == "monitor.resolved"
        data = {
            "severity": "info" if resolved else str(labels.get("severity") or "important"),
            "title": f"{name} {'resolved' if resolved else 'firing'}",
            "agent": name,
            "summary": ann.get("summary") or ann.get("description"),
            **{k: v for k, v in labels.items() if k not in ("alertname", "severity")},
        }
        await self.bus.publish_json(ALERTS, kind, data)
