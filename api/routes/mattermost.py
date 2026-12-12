"""Mattermost slash command `/trend [btc|eth]`: a rule-based chart read, posted in the channel.

Mattermost calls http://api:8000/integrations/mattermost/command over the internal Docker
network (set it as the command's Request URL; Mattermost needs
ALLOWEDUNTRUSTEDINTERNALCONNECTIONS=api). Authenticated by the command's token
(MATTERMOST_COMMAND_TOKEN, compared in constant time); read-only: it never places orders.
"""

from __future__ import annotations

import hmac
import json
import logging
from typing import Any
from urllib.parse import parse_qs

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from api.deps import AppState, state
from engine.analysis.trend import load_report
from engine.common.mmformat import trend_message

log = logging.getLogger("api.mattermost")
router = APIRouter(tags=["mattermost"])
SYMBOLS = {"btc": "BTCUSD", "btcusd": "BTCUSD", "eth": "ETHUSD", "ethusd": "ETHUSD"}
HELP = (
    "**/trend** BTC trend (all timeframes) · **/trend eth** ETH · **/trend help** this text.\n"
    "A rule-based read of the charts (EMA 20/50, RSI, ATR, support / resistance, funding,"
    " major news). Not advice; orders only in the app."
)
PER_MIN = 20


def _params(request: Request, body: bytes) -> dict[str, str]:
    """Slash command fields from the query string (GET), a form body or a JSON body."""
    out = {k: v for k, v in request.query_params.items()}
    if "json" in request.headers.get("content-type", ""):
        try:
            data = json.loads(body or b"{}")
        except ValueError:
            data = {}
        if isinstance(data, dict):
            out.update({k: str(v) for k, v in data.items()})
    else:
        out.update({k: v[0] for k, v in parse_qs(body.decode("utf-8", "replace")).items()})
    return out


def _private(text: str) -> dict[str, Any]:
    return {"response_type": "ephemeral", "text": text}


@router.api_route(
    "/integrations/mattermost/command", methods=["GET", "POST"], include_in_schema=False
)
async def command(request: Request, st: AppState = Depends(state)) -> JSONResponse:  # noqa: B008
    expected = st.settings.mattermost_command_token
    if not expected:
        return JSONResponse({"error": "not_found"}, status_code=404)
    body = await request.body()
    if len(body) > 8192:
        return JSONResponse(_private("Request too large."), status_code=413)
    form = _params(request, body)
    auth = request.headers.get("authorization", "")
    sent = auth[6:].strip() if auth.lower().startswith("token ") else form.get("token", "")
    if not hmac.compare_digest(sent.encode(), expected.encode()):
        log.warning(
            "slash command refused",
            extra={
                "reason": "no token" if not sent else f"token mismatch (length {len(sent)})",
                "content_type": request.headers.get("content-type", ""),
                "method": request.method,
            },
        )
        return JSONResponse(_private("Not allowed."), status_code=401)
    key = st.bus.prefix + "mm:trend:rate"
    n = await st.bus.redis.incr(key)
    if n == 1:
        await st.bus.redis.expire(key, 60)
    if n > PER_MIN:
        return JSONResponse(_private("Too many requests, try again in a minute."))
    args = form.get("text", "").strip().lower().split()
    if args and args[0] in ("help", "?"):
        return JSONResponse(_private(HELP))
    symbol = SYMBOLS.get(args[0] if args else "btc")
    if symbol is None:
        return JSONResponse(_private(f"Unknown symbol. {HELP}"))
    report = await load_report(st.pool, symbol)
    if report is None:
        return JSONResponse(_private(f"Not enough {symbol} candles stored yet."))
    return JSONResponse(trend_message(report))
