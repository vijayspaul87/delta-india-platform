"""Auto-trading bot for the app: mode, caps, entries, strategy settings, results and trades.

Off / Paper and lowering a cap take effect at once; going Live, raising a cap, turning on
limit entries (or letting them wait longer) for a live bot, or changing the strategy while
Live needs a fresh step-up (passkey / authenticator code). The same rules
as Mattermost `/bot`. Every change is audited and posted to the alerts.
"""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from api.deps import Ctx, ctx, jload
from engine.agents.setups.bot import Bot
from engine.analysis import entrytags, ideadesk, oldyears, paper, qualitybook
from engine.analysis.entry import StrategyParams
from engine.common.trading.streams import ALERTS
from engine.strategies.registry import (
    CLUB_STRATEGY,
    CONVICTION_STRATEGY,
    SMC_STRATEGIES,
    WIDE_STRATEGY,
)

router = APIRouter(tags=["bot"])


class BotConfigBody(BaseModel):
    mode: Literal["off", "paper", "live"] | None = None
    risk_usd: Decimal | None = Field(default=None, gt=0, le=Decimal(100_000))
    max_trades_day: int | None = Field(default=None, ge=0, le=100)
    params: StrategyParams | None = None
    limit_entries: bool | None = None
    limit_wait_min: int | None = Field(default=None, ge=1, le=120)


@router.get("/bot")
async def bot_status(
    limit: int = Query(50, ge=1, le=500),
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, Any]:
    status = await Bot(c.st.pool, c.st.bus).status()
    trades = await c.st.pool.fetch(
        "SELECT t.*, (t.risk_usd / nullif(t.size * coalesce(p.contract_value, 1), 0))::float8"
        " AS risk_points FROM bot_trades t LEFT JOIN products p ON p.symbol = t.symbol"
        " ORDER BY t.id DESC LIMIT $1",
        limit,
    )
    cfg = status["config"]
    try:
        params = StrategyParams.model_validate(jload(cfg.get("params")) or {})
    except ValueError:
        params = StrategyParams()
    cfg["params"] = params.model_dump()
    return {
        **status,
        "trades": [dict(r) for r in trades],
        "param_defaults": StrategyParams().model_dump(),
        "symbols_available": c.st.settings.md_symbol_list,
    }


@router.get("/bot/leaderboard")
async def bot_leaderboard(
    mode: Literal["paper", "live"] = "paper",
    period: Literal["today", "7d", "30d", "all"] = "today",
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, Any]:
    """Live table: which strategy is doing best (closed + open trades, in R and USD)."""
    return await paper.leaderboard(c.st.pool, mode, period)


@router.get("/bot/analysis")
async def bot_analysis(
    mode: Literal["paper", "live"] = "paper",
    days: int = Query(30, ge=0, le=3650),  # 0 = all time
    strategy: str | None = Query(None, max_length=64),
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, Any]:
    """Per-strategy results of the bot's closed trades, splits, and the latest backtest."""
    return await paper.load(c.st.pool, mode, days or None, strategy)


@router.get("/bot/entry-tags")
async def bot_entry_tags(
    days: int = Query(90, ge=1, le=365),
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, Any]:
    """Closed trades grouped by where they were entered (engine/analysis/entrytags.py)."""
    return await entrytags.board(c.st.pool, days)


@router.put("/bot/config")
async def set_bot_config(body: BotConfigBody, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    cur = await c.st.pool.fetchrow("SELECT * FROM bot_config WHERE id = 1")
    if cur is None:
        raise HTTPException(409, {"error": "not_ready", "detail": "bot_config is missing"})
    live_now = cur["mode"] == "live"
    old_params = jload(cur["params"]) or {}
    changes: dict[str, Any] = {}
    riskier = []
    if body.mode is not None and body.mode != cur["mode"]:
        changes["mode"] = body.mode
        if body.mode == "live":
            riskier.append("going live")
    if body.risk_usd is not None and body.risk_usd != cur["risk_usd"]:
        changes["risk_usd"] = body.risk_usd
        if body.risk_usd > cur["risk_usd"]:
            riskier.append("raising the risk per trade")
    if body.max_trades_day is not None and body.max_trades_day != cur["max_trades_day"]:
        changes["max_trades_day"] = body.max_trades_day
        if body.max_trades_day > cur["max_trades_day"]:
            riskier.append("raising the trades per day")
    live_after = changes.get("mode", cur["mode"]) == "live"
    if body.limit_entries is not None and body.limit_entries != cur["limit_entries"]:
        changes["limit_entries"] = body.limit_entries
        if body.limit_entries and live_after:
            riskier.append("adding limit entries to a live bot")
    if body.limit_wait_min is not None and body.limit_wait_min != cur["limit_wait_min"]:
        changes["limit_wait_min"] = body.limit_wait_min
        if body.limit_wait_min > cur["limit_wait_min"] and live_after:
            riskier.append("letting live limit orders wait longer")
    if body.params is not None:
        new_params = body.params.model_dump()
        if new_params != StrategyParams.model_validate(old_params or {}).model_dump():
            changes["params"] = new_params
            if live_now or changes.get("mode") == "live":
                riskier.append("changing the strategy of a live bot")
    if not changes:
        return {"changed": {}}
    if riskier:
        c.require_stepup(" and ".join(riskier))
    sets, vals = [], []
    for k, v in changes.items():
        vals.append(json.dumps(v) if k == "params" else v)
        sets.append(f"{k} = ${len(vals)}{'::jsonb' if k == 'params' else ''}")
    vals.append(c.actor)
    await c.st.pool.execute(
        f"UPDATE bot_config SET {', '.join(sets)}, updated_by = ${len(vals)},"  # noqa: S608
        " updated_at = now() WHERE id = 1",
        *vals,
    )
    await c.audit("bot.config", None, changes=json.loads(json.dumps(changes, default=str)))
    summary = ", ".join(k.replace("_", " ") for k in changes)
    await c.st.bus.publish_json(
        ALERTS,
        "bot.config",
        {
            "severity": "critical" if changes.get("mode") == "live" else "important",
            "agent": "bot.config",
            "title": f"Bot changed in the app: {summary}"
            + (f" (mode {changes['mode']})" if "mode" in changes else ""),
            "by": c.actor,
        },
    )
    return {"changed": json.loads(json.dumps(changes, default=str))}


# idea alert kind -> the paper strategy that measures that idea type (engine/agents/setups)
IDEA_KINDS = {
    "signal.confluence": "confluence",
    "signal.near": "missed_near",
    "signal.reversal": "missed_reversal",
    "signal.retest": "missed_retest",
    "signal.failed": "missed_failed",
    "signal.frvp": "frvp_poc",
}
# smart money signals are paper-traded without an alert: listed with their on / off switch only
IDEA_STRATEGY_NAMES = [
    *IDEA_KINDS.values(),
    "confluence_strong",
    CLUB_STRATEGY,
    WIDE_STRATEGY,
    CONVICTION_STRATEGY,
    *SMC_STRATEGIES.values(),
]


@router.get("/bot/desk")
async def bot_desk(c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """Claude's idea desk (engine/analysis/ideadesk.py): its strategies, their tests and paper
    record. Read-only."""
    return await ideadesk.board(c.st.pool)


@router.post("/bot/desk/run", status_code=202)
async def bot_desk_run(c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """Ask Claude for new strategies now (paper only, so no step-up)."""
    rid, msg = await ideadesk.ask_now(c.st.pool, c.actor)
    if rid is None:
        raise HTTPException(409, {"error": "busy", "detail": msg})
    await c.audit("desk.run", str(rid))
    return {"id": rid, "detail": msg}


@router.post("/bot/desk/{iid}/stop")
async def bot_desk_stop(iid: int, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """Take one of Claude's strategies off paper."""
    if not await ideadesk.stop(c.st.pool, iid, c.actor):
        raise HTTPException(409, {"error": "not_on_paper", "detail": "This idea is not running."})
    await c.audit("desk.stop", str(iid))
    return {"id": iid, "status": "retired"}


@router.get("/bot/quality")
async def bot_quality(
    days: int = Query(30, ge=1, le=365),
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, Any]:
    """The quality book (engine/analysis/qualitybook.py): paper trades of the strategies that held
    up out of sample, one position per symbol, R after fees. Read-only."""
    return await qualitybook.board(c.st.pool, days)


@router.get("/bot/old-years")
async def bot_old_years(c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """The bots on 2020 to 2023, years they were not tuned on (engine/analysis/oldyears.py), and
    which are trading now. Read-only: pausing is PUT /strategies/{name}/state."""
    return await oldyears.board(c.st.pool)


@router.get("/bot/ideas")
async def bot_ideas(
    type: str | None = Query(None, max_length=40),
    days: int = Query(14, ge=1, le=90),
    limit: int = Query(100, ge=1, le=500),
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, Any]:
    """Recent idea alerts (confluence, near misses, reversals, retests, false breaks) with the
    paper trade each one opened in its idea-type strategy: open, or how it ended in USD and
    R. `type` = one strategy name to filter. Ideas for manual orders: never traded for real."""
    kinds = [k for k, v in IDEA_KINDS.items() if type in (None, "", v)]
    rows = await c.st.pool.fetch(
        "SELECT a.ts, a.kind, a.payload, t.result, t.pnl_usd, t.risk_usd, t.closed_at,"
        " t.exit_price FROM alert_log a"
        " LEFT JOIN bot_trades t ON t.mode = 'paper'"
        "  AND t.setup_id = ($3::jsonb->>a.kind) || ':' || (a.payload->>'symbol') || ':'"
        "  || split_part(a.payload->>'id', ':', 3)"
        " WHERE a.kind = ANY($4::text[]) AND a.ts > now() - make_interval(days => $1)"
        " ORDER BY a.ts DESC LIMIT $2",
        days,
        limit,
        json.dumps(IDEA_KINDS),
        kinds,
    )
    ideas = []
    for r in rows:
        p = jload(r["payload"]) or {}
        pnl, risk = r["pnl_usd"], r["risk_usd"]
        ideas.append(
            {
                "ts": r["ts"],
                "type": IDEA_KINDS[r["kind"]],
                "symbol": p.get("symbol"),
                "side": p.get("side"),
                "score": p.get("score"),
                "max": p.get("max"),
                "strong": bool(p.get("strong")),
                "entry": p.get("entry"),
                "stop": p.get("stop"),
                "target_2r": p.get("target_2r"),
                "trend": p.get("trend"),
                "why": p.get("why"),
                "paper": None
                if risk is None
                else {
                    "result": r["result"] or "open",
                    "pnl_usd": pnl,
                    "r": round(float(pnl) / float(risk), 2) if pnl is not None and risk else None,
                    "exit_price": r["exit_price"],
                },
            }
        )
    states = {
        x["name"]: {"state": x["state"], "paused": x["paused"]}
        for x in await c.st.pool.fetch(
            "SELECT name, state, paused FROM strategies WHERE name = ANY($1::text[])",
            IDEA_STRATEGY_NAMES,
        )
    }
    return {"ideas": ideas, "strategies": states, "days": days}
