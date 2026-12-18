"""Jarvis's build list (jarvis_ideas) as Markdown, for the owner to paste into a Claude Code
session: `python -m engine.jarvis.ideas` (server: bash scripts/server.sh jarvis-ideas)."""

from __future__ import annotations

import asyncio
from typing import Any


def markdown(rows: list[Any]) -> str:
    if not rows:
        return ""
    out = ["Jarvis's build list (TradeArena). Pick what makes sense; follow CLAUDE.md:", ""]
    for i, r in enumerate(rows, 1):
        out.append(f"{i}. **{r['title']}** (#{r['id']}): {r['why']}")
        if r["evidence"]:
            out.append(f"   Evidence: {r['evidence']}")
    return "\n".join(out)


async def main() -> None:
    from engine.common.config import get_settings
    from engine.common.db import connect_pool

    pool = await connect_pool(get_settings().postgres_dsn, max_size=1)
    try:
        rows = await pool.fetch("SELECT * FROM jarvis_ideas WHERE status = 'open' ORDER BY id")
    finally:
        await pool.close()
    print(markdown(rows) or "The build list is empty.")


if __name__ == "__main__":
    asyncio.run(main())
