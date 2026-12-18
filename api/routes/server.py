"""Server page: how the VPS is doing (disk, memory, CPU, database, Redis, agents, version),
alarms, the renewal date (reminders come from the alerts agent) and Grafana's address."""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime
from typing import Any

import httpx
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from api.deps import Ctx, ctx
from engine.common import hoststats

log = logging.getLogger("api.server")
router = APIRouter(tags=["server"])
AGENTS = (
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
)


class ServerInfoBody(BaseModel):
    renewal_date: date | None = None
    provider: str = Field("", max_length=100)
    notes: str = Field("", max_length=1000)


async def _grafana_up(url: str) -> bool:
    try:
        async with httpx.AsyncClient(timeout=1.5) as http:
            r = await http.get(f"{url}/api/health")
        return r.status_code == 200
    except Exception:
        return False


@router.get("/server/status")
async def server_status(c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    pool = c.st.pool
    d, m, ld = hoststats.disk(), hoststats.memory(), hoststats.load()
    db_size = await pool.fetchval("SELECT pg_database_size(current_database())")
    tables = await pool.fetch(
        "SELECT relname AS name, pg_total_relation_size(c.oid) AS bytes FROM pg_class c"
        " JOIN pg_namespace n ON n.oid = c.relnamespace WHERE c.relkind IN ('r','p')"
        " AND n.nspname = 'public' ORDER BY bytes DESC LIMIT 6"
    )
    chunks: list[Any] = []
    try:  # timescale stores candles / ticks in chunks: their real size is per hypertable
        if await pool.fetchval("SELECT 1 FROM pg_extension WHERE extname = 'timescaledb'"):
            chunks = await pool.fetch(
                "SELECT h.hypertable_name AS name, sum(s.total_bytes) AS bytes"
                " FROM timescaledb_information.hypertables h, LATERAL hypertable_detailed_size("
                " format('%I.%I', h.hypertable_schema, h.hypertable_name)::regclass) s"
                " GROUP BY h.hypertable_name"
            )
    except Exception:
        log.warning("hypertable sizes unavailable", exc_info=True)
    info = await c.st.bus.redis.info("memory")
    agents = {a: await c.st.bus.health(a) for a in AGENTS}
    srv = await pool.fetchrow("SELECT * FROM server_info WHERE id = 1")
    dep = await pool.fetchrow("SELECT head, checked_at, recent FROM deploy_state WHERE id = 1")
    grafana_url = c.st.settings.grafana_root_url
    grafana_up = await _grafana_up(c.st.settings.grafana_internal_url)
    today = datetime.now(UTC).date()
    renewal = srv["renewal_date"] if srv else None
    alarms = hoststats.alarms(d, m, ld, renewal, today)
    down = [a for a, h in agents.items() if h is None]
    if down:
        alarms.append({"level": "critical", "text": f"Not reporting: {', '.join(down)}"})
    by_name = {r["name"]: int(r["bytes"]) for r in tables}
    for r in chunks:  # hypertables: the detailed size includes all their chunks
        by_name[r["name"]] = int(r["bytes"])
    biggest = sorted(by_name.items(), key=lambda x: -x[1])[:6]
    return {
        "disk": d,
        "memory": m,
        "load": ld,
        "database": {
            "bytes": int(db_size or 0),
            "tables": [{"name": n, "bytes": b} for n, b in biggest],
        },
        "redis": {
            "used_bytes": int(info.get("used_memory", 0)),
            "peak_bytes": int(info.get("used_memory_peak", 0)),
        },
        "agents": {a: ({"ts": h.get("ts")} if h else None) for a, h in agents.items()},
        "version": {
            "head": dep["head"][:7] if dep else None,
            "checked_at": dep["checked_at"] if dep else None,
        },
        "server": {
            "renewal_date": renewal,
            "provider": srv["provider"] if srv else "",
            "notes": srv["notes"] if srv else "",
            "days_left": (renewal - today).days if renewal else None,
        },
        "grafana": {"url": grafana_url, "up": grafana_up},
        "alarms": alarms,
    }


@router.put("/server/info")
async def set_server_info(body: ServerInfoBody, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    await c.st.pool.execute(
        "UPDATE server_info SET renewal_date = $1, provider = $2, notes = $3, updated_by = $4,"
        " updated_at = now() WHERE id = 1",
        body.renewal_date,
        body.provider.strip(),
        body.notes.strip(),
        c.actor,
    )
    await c.audit("server.info", None, renewal_date=str(body.renewal_date), provider=body.provider)
    return body.model_dump(mode="json")
