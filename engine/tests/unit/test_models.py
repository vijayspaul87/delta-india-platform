"""The Claude models in one place (engine/common/models.py): the fallback order, prices, what a
request may carry on each family, and the answers read the same way whichever model wrote them."""

import json
import re
from pathlib import Path

import pytest

from engine.analysis import marketjournal as mj
from engine.analysis import tradereview as tr
from engine.common import models as M
from engine.common.config import Settings

ROOT = Path(__file__).resolve().parents[3]


def test_model_names_live_in_one_module():
    """No model name in the code outside models.py: a switch is a setting, never a code search."""
    name = re.compile(r"claude-(opus|sonnet|haiku|fable|mythos)")
    found = [
        str(p.relative_to(ROOT))
        for top in ("engine", "api")
        for p in (ROOT / top).rglob("*.py")
        if "tests" not in p.parts and name.search(p.read_text("utf-8"))
    ]
    assert found == ["engine/common/models.py"]


def test_every_model_setting_is_a_listed_task():
    s = Settings()
    fields = [f for f in Settings.model_fields if f.endswith("_model")]
    changed = s.model_copy(update={f: f"x-{f}" for f in fields})
    assert set(M.tasks(changed).values()) == {f"x-{f}" for f in fields}
    empty = s.model_copy(update={"ai_checkin_model": "", "jarvis_ask_model": ""})
    assert all(M.tasks(empty).values())  # "" = the model it falls back to
    assert set(M.tasks(s).values()) <= set(M.CHAIN) <= set(M.KNOWN)


def test_fallback_order_stays_in_the_chain():
    assert M.fallbacks(M.OPUS) == [M.SONNET, M.HAIKU]
    assert M.fallbacks(M.SONNET) == [M.HAIKU, M.OPUS]
    assert M.fallbacks(M.HAIKU) == [M.SONNET, M.OPUS]  # the last one has a stand-in too
    # a model outside the chain: its own family first, then as that one
    assert M.fallbacks("claude-sonnet-4-6") == [M.SONNET, M.HAIKU, M.OPUS]
    assert M.fallbacks("something-else") == list(M.CHAIN)


def test_names_and_prices():
    assert M.family("claude-haiku-4-5-20251001") == "haiku"
    assert M.version("claude-haiku-4-5-20251001") == (4, 5)
    assert M.version("claude-opus-4-20250514") == (4, 0) and M.version("claude-opus-5") == (5, 0)
    assert M.family("gpt") == "" and M.version("gpt") == (0, 0)
    assert M.price("claude-sonnet-9-1") == M.KNOWN[M.SONNET]  # unknown: its family's price
    assert M.price("claude-other-1") == M.KNOWN[M.OPUS]  # else the dearest


def test_requests_fit_the_family():
    assert M.short_answer(M.HAIKU, 200) == {"max_tokens": 200, "thinking": {"type": "disabled"}}
    for m in (M.OPUS, M.SONNET):  # they refuse "disabled"; thinking needs room under the cap
        assert M.short_answer(m, 200) == {"max_tokens": 2000}


REVIEW = {"grade": "B", "verdict": "v", "analysis": "a", "improve": "i", "tags": ["nope"]}
CHECKIN = {
    "headline": "h", "answers": {"levels": "x"}, "bias": "up", "confidence": "high",
    "target": 101, "invalid": 99, "horizon_min": "60", "watch": "w",
    "signal": "BUY", "entry": 100, "stop": 99, "signal_why": "y",
}  # fmt: skip
# How one model may write what another writes differently: spacing, numbers as text, more fields.
STYLES = {
    "compact": lambda d: json.dumps(d, separators=(",", ":")),
    "indented": lambda d: "\n" + json.dumps(d, indent=2) + "\n",
    "extra field": lambda d: json.dumps({"note": "more", **d}),
    "numbers as text": lambda d: json.dumps(
        {k: str(v) if isinstance(v, int) else v for k, v in d.items()}
    ),
}


@pytest.mark.parametrize("model", M.CHAIN)
def test_answers_are_read_the_same_from_every_model(model):
    for style, write in STYLES.items():
        r = tr._parse(write(REVIEW), model)
        assert (r.grade, r.verdict, r.analysis, r.improve) == ("B", "v", "a", "i"), style
        assert r.tags == [] and r.model == model
        c = mj._parse(write(CHECKIN), model)
        assert (c.bias, c.confidence, c.horizon_min, c.signal) == ("up", "high", 60, "BUY"), style
        assert (c.target, c.invalid, c.entry, c.stop) == (101, 99, 100, 99) and c.model == model
    # a value outside the list becomes the careful one
    assert tr._parse(json.dumps({**REVIEW, "grade": "A++"}), model).grade == "C"
    odd = mj._parse(json.dumps({**CHECKIN, "signal": "YOLO", "bias": "moon"}), model)
    assert (odd.signal, odd.bias) == ("NO_TRADE", "range")
    # a missing required field, or no JSON at all, is an error, never a guess
    for field in ("grade", "verdict", "analysis", "improve"):
        with pytest.raises(tr.ReviewError):
            tr._parse(json.dumps({k: v for k, v in REVIEW.items() if k != field}), model)
    needed = ("headline", "answers", "bias", "confidence", "target", "invalid", "horizon_min",
              "watch")  # fmt: skip
    for field in needed:
        with pytest.raises(tr.ReviewError):
            mj._parse(json.dumps({k: v for k, v in CHECKIN.items() if k != field}), model)
    with pytest.raises(tr.ReviewError):
        mj._parse("Here is my view: up", model)
