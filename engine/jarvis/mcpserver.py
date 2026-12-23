"""Jarvis's tools for `claude -p` (owner, 2026-12-23: Jarvis runs on the Claude plan too).

`claude -p` starts this as an MCP server over stdio for ONE task:
    python -m engine.jarvis.mcpserver <task id>
It serves exactly the tools of engine/jarvis/tools.py, run through the same `run_tool` (tier
table, the news rule, never an order), and logs every call as a step of the task, as the API
loop does. It also brings the owner into the thought: a note typed while Jarvis works comes
back with the next tool result, "answer now" and the round limit ask for the answer, and a
cancelled task refuses every tool.

Protocol: MCP over stdio, newline-delimited JSON-RPC 2.0 (initialize, tools/list, tools/call,
ping). Only JSON-RPC goes to stdout; logs go to stderr.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys
from typing import Any

from engine.jarvis import tools as T

log = logging.getLogger(__name__)

PROTOCOL = "2025-06-18"
STOP = (
    "{why}. Do not call any more tools: give your answer now from what you have, saying what"
    " you could not check."
)


def tool_list() -> list[dict[str, Any]]:
    return [
        {"name": t.name, "description": t.description, "inputSchema": t.schema} for t in T.TOOLS
    ]


class Session:
    """One task's tool calls (the state that lives between calls: rounds, the news flag)."""

    def __init__(self, ctx: T.Ctx, max_rounds: int) -> None:
        self.ctx, self.max_rounds, self.rounds = ctx, max_rounds, 0

    async def start(self) -> None:
        from engine.jarvis import engine as E

        c = self.ctx
        t = await c.pool.fetchrow("SELECT trigger_kind FROM jarvis_tasks WHERE id = $1", c.task_id)
        c.outside = ("news" in str(t["trigger_kind"]) if t else False) or bool(
            await c.pool.fetchval(
                "SELECT 1 FROM jarvis_steps WHERE task_id = $1 AND detail->>'tool' = ANY($2)"
                " LIMIT 1",
                c.task_id,
                list(T.OUTSIDE_TEXT),
            )
        )
        self._step = E.step
        self._short = E._short

    async def call(self, name: str, args: dict[str, Any]) -> tuple[str, bool]:
        c = self.ctx
        cur = await c.pool.fetchrow(
            "SELECT status, steer, finish FROM jarvis_tasks WHERE id = $1", c.task_id
        )
        if cur is None or cur["status"] == "cancelled":
            return "The owner cancelled this task: stop now.", False
        if cur["finish"]:
            return STOP.format(why="The owner asked for the answer now"), False
        if self.rounds >= self.max_rounds:
            return STOP.format(why=f"Tool limit {self.max_rounds} reached"), False
        self.rounds += 1
        tier, out, ok = await T.run_tool(c, name, args or {})
        await self._step(
            c.pool,
            c.task_id,
            "act" if tier in T.ACTS and ok else "tool" if ok else "error",
            f"{name}({self._short(args or {}, 80)}) -> {self._short(out, 120)}",
            {"tool": name, "tier": tier, "input": args, "result": out, "change": c.change},
        )
        await c.pool.execute("UPDATE jarvis_tasks SET rounds = rounds + 1 WHERE id = $1", c.task_id)
        if cur["steer"]:
            await c.pool.execute("UPDATE jarvis_tasks SET steer = NULL WHERE id = $1", c.task_id)
            await self._step(c.pool, c.task_id, "think", f"Owner steered: {cur['steer']}")
            out += f"\n\nOwner's note: {cur['steer']}"
        return out, ok


async def handle(session: Session, msg: dict[str, Any]) -> dict[str, Any] | None:
    """One JSON-RPC message -> its reply (None for a notification)."""
    mid, method = msg.get("id"), msg.get("method")
    if mid is None:
        return None  # notifications (initialized, cancelled): nothing to answer
    p = msg.get("params") or {}
    if method == "initialize":
        result: Any = {
            "protocolVersion": p.get("protocolVersion") or PROTOCOL,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "jarvis", "version": "1"},
        }
    elif method == "tools/list":
        result = {"tools": tool_list()}
    elif method == "tools/call":
        out, ok = await session.call(str(p.get("name")), p.get("arguments") or {})
        result = {"content": [{"type": "text", "text": out}], "isError": not ok}
    elif method == "ping":
        result = {}
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "unknown"}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


async def serve(session: Session, reader: Any, write: Any) -> None:
    while line := await reader.readline():
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        try:
            reply = await handle(session, msg)
        except Exception as e:  # a broken call must not end the thought
            log.exception("jarvis mcp call failed")
            reply = {"jsonrpc": "2.0", "id": msg.get("id"),
                     "error": {"code": -32603, "message": str(e)[:300]}}  # fmt: skip
        if reply is not None:
            write((json.dumps(reply, default=str) + "\n").encode())


async def main(task_id: int) -> None:
    from engine.common.bus import RedisBus
    from engine.common.config import get_settings
    from engine.common.db import connect_pool

    logging.basicConfig(stream=sys.stderr, level=logging.WARNING)
    s = get_settings()
    pool = await connect_pool(s.postgres_dsn, max_size=2)
    bus = RedisBus.from_url(s.redis_url)
    session = Session(T.Ctx(pool, bus, task_id, settings=s), s.jarvis_max_rounds)
    await session.start()
    loop = asyncio.get_running_loop()
    reader = asyncio.StreamReader()
    await loop.connect_read_pipe(lambda: asyncio.StreamReaderProtocol(reader), sys.stdin)

    def write(b: bytes) -> None:
        sys.stdout.buffer.write(b)
        sys.stdout.buffer.flush()

    try:
        await serve(session, reader, write)
    finally:
        await bus.aclose()
        await pool.close()


if __name__ == "__main__":
    asyncio.run(main(int(sys.argv[1])))
