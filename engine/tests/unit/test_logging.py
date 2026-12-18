import logging

from engine.common import jsonx
from engine.common.logging import MASK, JsonFormatter, mask, register_secret


def _record(msg, **extra):
    r = logging.LogRecord("t", logging.INFO, __file__, 1, msg, None, None)
    for k, v in extra.items():
        setattr(r, k, v)
    return r


def test_registered_values_masked_everywhere():
    register_secret("SUPERSECRETVALUE42")
    out = JsonFormatter().format(
        _record("got SUPERSECRETVALUE42", data={"x": "SUPERSECRETVALUE42"})
    )
    assert "SUPERSECRETVALUE42" not in out
    jsonx.loads(out)  # still valid JSON


def test_header_patterns_masked():
    text = 'headers {"api-key": "abc123def", "signature": "deadbeefcafe", "timestamp": "17"}'
    out = mask(text)
    assert "abc123def" not in out and "deadbeefcafe" not in out
    assert '"timestamp": "17"' in out


def test_bearer_and_kv():
    out = mask("Authorization: Bearer eyJhbGciOi.x.y password=hunter2 api_secret=zzz")
    for s in ("eyJhbGciOi", "hunter2", "zzz"):
        assert s not in out
    assert MASK in out


def test_short_values_not_registered():
    register_secret("abc")  # too short, would mangle normal text
    assert mask("abc") == "abc"


def test_exception_text_masked():
    register_secret("EXCSECRET999")
    try:
        raise ValueError("failed with EXCSECRET999")
    except ValueError:
        import sys

        r = _record("boom")
        r.exc_info = sys.exc_info()
        out = JsonFormatter().format(r)
    assert "EXCSECRET999" not in out
