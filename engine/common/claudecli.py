"""Claude through the owner's Claude subscription: `claude -p` (Claude Code, headless) instead of
the API key, for the one-shot AI calls (trade reviews, the analyst, the market journal, the
screen-command reader, translations). Owner's choice for personal use (2026-12-23).

`client(settings)` returns an object with the same `messages.create` / `beta.messages.create`
call the API client has, so the callers do not change: each call runs one `claude -p` with
`--output-format stream-json` (and `--json-schema` when the caller asks for a JSON answer), no
tools, in an empty folder with a fresh HOME and only the environment it needs (never the API key or
any Delta key). If a call fails and an API key is set, the same request goes to the API.

Jarvis's agent runs on it too (engine/jarvis/engine.py `_work_cli`): its tools are served to
`claude -p` by engine/jarvis/mcpserver.py, allowed by name, and nothing else.

AI_BACKEND: "auto" (default: the subscription when CLAUDE_CODE_OAUTH_TOKEN is set, else the
API key), "cli" or "api". The token comes from `claude setup-token` (one year) and lives only
in the server's .env.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
from types import SimpleNamespace
from typing import Any

from anthropic.types.beta import BetaTextBlock

from engine.common import claudeusage
from engine.common.config import Settings

log = logging.getLogger(__name__)

HOME = "/tmp/tradearena-claude"  # noqa: S108 (fixed path, private to the container) the engine containers are read-only except /tmp
_slots = asyncio.Semaphore(3)  # at most 3 claude processes at a time per container


class CliError(Exception):
    """A `claude -p` call that failed; the message is plain text for the owner."""


class ModelGoneError(CliError):
    """The model does not exist or is not offered to this plan: nothing ran. The caller goes to
    the next model (engine/common/modelswitch.py), never to the paid API."""


def _model_gone(d: dict[str, Any]) -> bool:
    """A failed run's result event: 404 before any model answered. (After an answer Jarvis's
    tools may have acted, and the same task must not run twice.)"""
    return d.get("api_error_status") == 404 and not d.get("modelUsage")


def cli_on(s: Settings) -> bool:
    if s.ai_backend == "cli":
        return True
    return s.ai_backend == "auto" and bool(s.claude_code_oauth_token)


def ai_on(s: Settings) -> bool:
    """The one-shot AI calls can run (subscription or API key)."""
    return cli_on(s) or bool(s.anthropic_api_key)


def backend_text(s: Settings) -> str:
    if cli_on(s):
        return "Claude subscription (claude -p)" + (
            ", API key as backup" if s.anthropic_api_key else ""
        )
    return "API key" if s.anthropic_api_key else "off (no token or API key)"


def _env(s: Settings) -> dict[str, str]:
    """Only what claude needs: never ANTHROPIC_API_KEY (it would win over the subscription)
    nor any other secret of the container."""
    return {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "HOME": HOME,
        "LANG": "C.UTF-8",
        "CLAUDE_CODE_OAUTH_TOKEN": s.claude_code_oauth_token,
        "DISABLE_TELEMETRY": "1",
        "DISABLE_AUTOUPDATER": "1",
        "DISABLE_UPDATES": "1",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "CLAUDE_CODE_MAX_RETRIES": "2",
    }


def args(
    s: Settings, *, model: str, system: str, effort: str | None, schema: dict[str, Any] | None
) -> list[str]:
    a = [
        s.claude_cli_path, "-p", "--output-format", "stream-json", "--verbose", "--model", model,
        "--system-prompt", system, "--tools", "", "--strict-mcp-config",
        "--no-session-persistence",
    ]  # fmt: skip
    if effort:
        a += ["--effort", effort]
    if schema is not None:
        a += ["--json-schema", json.dumps(schema)]
    return a


def events(out: bytes) -> list[dict[str, Any]]:
    """The run's events: one JSON object a line (stream-json), or one object (json)."""
    evs = []
    for line in out.splitlines():
        line = line.strip()
        if not line.startswith(b"{"):
            continue
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if isinstance(d, dict):
            evs.append(d)
    if not evs:
        try:
            d = json.loads(out)
        except ValueError:
            d = None
        if isinstance(d, dict):
            evs.append(d)
    return evs


def result_of(evs: list[dict[str, Any]]) -> dict[str, Any]:
    d: dict[str, Any] | None = next(
        (e for e in reversed(evs) if e.get("type", "result") == "result"), None
    )
    if d is None:
        raise CliError("claude -p gave no JSON result")
    return d


def parse(out: bytes, model: str, want_json: bool) -> SimpleNamespace:
    """The run's result event as an API-like response."""
    d = result_of(events(out))
    if d.get("is_error") or d.get("subtype", "success") != "success":
        err = ModelGoneError if _model_gone(d) else CliError
        raise err(str(d.get("result") or d.get("subtype") or "claude -p failed")[:300])
    if want_json:
        if d.get("structured_output") is None:
            raise CliError("claude -p gave no structured answer")
        text = json.dumps(d["structured_output"])
    else:
        text = str(d.get("result") or "")
    used = d.get("modelUsage") or {}
    u = d.get("usage") or {}
    stop = d.get("stop_reason") or "end_turn"
    return SimpleNamespace(
        stop_reason="refusal" if stop == "refusal" else "end_turn",
        model=next(iter(used), None) or model,
        content=[BetaTextBlock(type="text", text=text, citations=None)],
        usage=SimpleNamespace(
            input_tokens=int(u.get("input_tokens") or 0),
            output_tokens=int(u.get("output_tokens") or 0),
            cache_read_input_tokens=int(u.get("cache_read_input_tokens") or 0),
            cache_creation_input_tokens=int(u.get("cache_creation_input_tokens") or 0),
            subscription=True,  # paid by the plan: counted as $0 (engine.jarvis.engine.cost)
        ),
    )


def _text(messages: list[dict[str, Any]]) -> str:
    """The one user message, as text (the one-shot callers send exactly one)."""
    if len(messages) != 1 or messages[0].get("role") != "user":
        raise CliError("claude -p takes one user message here")
    c = messages[0]["content"]
    if isinstance(c, str):
        return c
    return "\n".join(str(b.get("text", "")) for b in c if b.get("type") == "text")


async def run(
    s: Settings,
    *,
    model: str,
    system: str,
    prompt: str,
    effort: str | None = None,
    schema: dict[str, Any] | None = None,
    extra: list[str] | None = None,
    limit_s: float | None = None,
) -> SimpleNamespace:
    """One `claude -p` run. `extra`: more flags (Jarvis: its MCP server and the allow rule)."""
    os.makedirs(os.path.join(HOME, "work"), exist_ok=True)
    limit = limit_s or s.claude_cli_timeout_s
    async with _slots:
        try:
            p = await asyncio.create_subprocess_exec(
                *args(s, model=model, system=system, effort=effort, schema=schema),
                *(extra or []),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=os.path.join(HOME, "work"),  # empty: no CLAUDE.md, settings or MCP config
                env=_env(s),
            )
        except OSError as e:
            raise CliError(f"claude is not installed here ({s.claude_cli_path})") from e
        try:
            out, err = await asyncio.wait_for(p.communicate(prompt.encode()), timeout=limit)
        except (TimeoutError, asyncio.CancelledError) as e:
            p.kill()
            await p.wait()
            if isinstance(e, asyncio.CancelledError):
                raise
            raise CliError(f"claude -p took over {limit:g}s") from e
    if not out.strip():
        msg = err.decode(errors="replace").strip()[-300:]
        raise CliError(f"claude -p failed (exit {p.returncode}): {msg or 'no output'}")
    evs = events(out)
    with contextlib.suppress(CliError):
        await _record(s, result_of(evs), claudeusage.from_stream(evs))
    return parse(out, model, schema is not None)


_redis: Any = None


async def _record(s: Settings, result: dict[str, Any], limits: dict[str, Any] | None) -> None:
    """Today's plan usage for the screen (engine/common/claudeusage.py); never in the way."""
    global _redis
    try:
        if _redis is None:
            from redis.asyncio import Redis

            _redis = Redis.from_url(s.redis_url, socket_connect_timeout=2, socket_timeout=2)
        await asyncio.wait_for(claudeusage.record(_redis, result, limits), timeout=3)
    except Exception as e:  # Redis down: the answer still counts
        log.debug("plan usage not recorded: %s", e)


class _Messages:
    def __init__(self, s: Settings, api: Any, beta: bool) -> None:
        self.s, self.api, self.beta = s, api, beta

    async def create(self, **kw: Any) -> Any:
        if kw.get("tools"):
            raise CliError("claude -p is not used for tool calls")
        cfg = kw.get("output_config") or {}
        fmt = cfg.get("format") or {}
        try:
            return await run(
                self.s,
                model=kw["model"],
                system=str(kw.get("system") or ""),
                prompt=_text(kw["messages"]),
                effort=cfg.get("effort"),
                schema=fmt.get("schema") if fmt.get("type") == "json_schema" else None,
            )
        except CliError as e:
            if self.api is None or isinstance(e, ModelGoneError):
                raise
            log.warning("claude -p failed (%s); asking the API instead", e)
            m = self.api.beta.messages if self.beta else self.api.messages
            return await m.create(**kw)


class CliClient:
    """Stands in for anthropic.AsyncAnthropic in the one-shot callers."""

    def __init__(self, s: Settings, timeout: float = 120.0) -> None:
        api = None
        if s.anthropic_api_key and s.ai_cli_fallback_api:
            import anthropic

            api = anthropic.AsyncAnthropic(api_key=s.anthropic_api_key, timeout=timeout)
        self.messages = _Messages(s, api, beta=False)
        self.beta = SimpleNamespace(messages=_Messages(s, api, beta=True))


def client(s: Settings, timeout: float = 120.0) -> Any:
    """The client for one-shot calls: the subscription when it is on, else the API key."""
    if cli_on(s):
        return CliClient(s, timeout)
    import anthropic

    return anthropic.AsyncAnthropic(api_key=s.anthropic_api_key, timeout=timeout)
