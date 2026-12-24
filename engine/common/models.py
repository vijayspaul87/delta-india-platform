"""The Claude models this platform knows: their names, prices and fallback order, in one place.

Which model a task uses is a setting (engine/common/config.py; its defaults come from here) and
only the owner changes it. No other module names a model: to move to a new one, set it in `.env`,
or add it here (KNOWN, and CHAIN when it may stand in for others).

Pure data and small rules: no network, no database. The fallback itself is in
engine/common/modelswitch.py.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from engine.common.config import Settings


@dataclass(frozen=True)
class Price:
    """USD per million tokens (a cache write is 1.25 x input)."""

    input: float
    output: float
    cache_read: float


OPUS = "claude-opus-5-5"
SONNET = "claude-sonnet-5-5"
HAIKU = "claude-haiku-5-5"

KNOWN: dict[str, Price] = {
    OPUS: Price(4.0, 20.0, 0.20),
    SONNET: Price(2.0, 10.0, 0.10),
    HAIKU: Price(0.10, 0.50, 0.01),
}
# The only models a task may fall back to, strongest first.
CHAIN: tuple[str, ...] = (OPUS, SONNET, HAIKU)

_NAME = re.compile(r"^claude-([a-z]+)-(\d{1,2})(?:-(\d{1,2}))?(?=$|-|\[)")


def family(model: str) -> str:
    """'opus', 'sonnet', 'haiku', ...; '' for a name that does not look like a Claude model."""
    m = _NAME.match(model)
    return m.group(1) if m else ""


def version(model: str) -> tuple[int, int]:
    """(5, 5) for a 5.5 model; (0, 0) when the name has no version."""
    m = _NAME.match(model)
    return (int(m.group(2)), int(m.group(3) or 0)) if m else (0, 0)


def fallbacks(model: str) -> list[str]:
    """What to try when `model` is not available, in order: only the weaker (cheaper) models
    below it in the chain, never a stronger one (a fallback up would cost more). The last model
    has nothing below it: it raises. A model outside the chain starts from the chain's model of
    its own family. Never anything else."""
    if model not in CHAIN:
        start = next((m for m in CHAIN if family(m) == family(model)), CHAIN[0])
        return [start, *fallbacks(start)]
    return list(CHAIN[CHAIN.index(model) + 1 :])


def price(model: str) -> Price:
    """The model's price; an unknown one counts as its family's known model, else the dearest
    (the daily budget must never be too optimistic)."""
    for name, p in KNOWN.items():
        if model.startswith(name):
            return p
    same = [p for name, p in KNOWN.items() if family(name) == family(model)]
    return max(same or KNOWN.values(), key=lambda p: p.output)


def cost(model: str, usage: Any) -> float:
    """USD for one response from its usage block ($0 for a call paid by the Claude plan)."""
    if getattr(usage, "subscription", False):
        return 0.0
    p = price(model)

    def g(name: str) -> int:
        return int(getattr(usage, name, 0) or 0)

    return (
        g("input_tokens") * p.input
        + g("output_tokens") * p.output
        + g("cache_read_input_tokens") * p.cache_read
        + g("cache_creation_input_tokens") * p.input * 1.25
    ) / 1_000_000


# ---- what differs between the families in a request


def effort(model: str) -> str:
    """Jarvis's effort level: Sonnet does his work well at low."""
    return "low" if family(model) == "sonnet" else "medium"


def short_answer(model: str, max_tokens: int) -> dict[str, Any]:
    """Request fields for a tiny answer. Haiku can switch thinking off; Opus and Sonnet refuse
    that (HTTP 400), so there it stays on and the cap leaves room for it."""
    if family(model) == "haiku":
        return {"max_tokens": max_tokens, "thinking": {"type": "disabled"}}
    return {"max_tokens": max(max_tokens, 2000)}


# ---- what each task uses now


def tasks(s: Settings) -> dict[str, str]:
    """Every AI task and the model it is set to."""
    return {
        "Analyst and trade reviews": s.ai_model,
        "Market journal, signals, review of strong alerts": s.ai_checkin_model or s.ai_model,
        "Jarvis: routine thoughts": s.jarvis_model,
        "Jarvis: live money, plan, report": s.jarvis_deep_model,
        "Jarvis: your questions": s.jarvis_ask_model or s.jarvis_deep_model,
        "Screen commands and translations": s.jarvis_screen_model,
    }
