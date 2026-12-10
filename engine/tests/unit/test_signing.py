"""Our signer must be byte-identical to the official delta-rest-client."""

import pytest
from delta_rest_client import delta_rest_client as official

from engine.common.delta import signing

CASES = [
    (None, None),
    ({"page_size": 100}, None),
    ({"symbol": "BTCUSD", "resolution": "1m", "start": 1, "end": 2}, None),
    ({"q": "a b&c=d/é"}, None),
    (None, {"product_id": 27, "size": 1, "side": "buy", "limit_price": "100.5"}),
    (None, {"orders": [{"id": 1}, {"id": 2}], "nested": {"x": None, "y": True}}),
]


@pytest.mark.parametrize(("query", "body"), CASES)
def test_matches_official_client(query, body):
    assert signing.query_string(query) == official.query_string(query)
    assert signing.body_string(body) == official.body_string(body)
    msg_ts = "1700000000"
    prehash = (
        "POST" + msg_ts + "/v2/orders" + official.query_string(query) + official.body_string(body)
    )
    expected = official.generate_signature("s3cr3t-value", prehash)
    got = signing.sign(
        "s3cr3t-value",
        "post",
        msg_ts,
        "/v2/orders",
        signing.query_string(query),
        signing.body_string(body),
    )
    assert got == expected


def test_known_vector():
    # HMAC-SHA256("secret", "GET1700000000/v2/wallet/balances"), computed independently.
    import hashlib
    import hmac

    expected = hmac.new(b"secret", b"GET1700000000/v2/wallet/balances", hashlib.sha256).hexdigest()
    assert signing.sign("secret", "GET", "1700000000", "/v2/wallet/balances", "", "") == expected


def test_timestamp_is_integer_seconds():
    assert signing.timestamp_str(1700000000.987) == "1700000000"


def test_auth_headers_shape():
    h = signing.auth_headers("k", "s", "GET", "/v2/wallet/balances", "", "", 1700000000.0)
    assert set(h) == {"api-key", "timestamp", "signature"}
    assert h["timestamp"] == "1700000000"
    assert len(h["signature"]) == 64


def test_docs_example_vector():
    # Inputs from docs.delta.exchange "Signing a Message". The signature printed in the docs
    # (ad767fea...) does not match its own openssl command; this value is what that exact
    # command and the official client both produce. Signing is also proven live (Phase 1).
    sig = signing.sign(
        "7b6f39dcf660ec1c7c664f612c60410a2bd0c258416b498bf0311f94228f",
        "GET",
        "1542110948",
        "/v2/orders",
        "?product_id=1&state=open",
        "",
    )
    assert sig == "4e38dda3e6477092f360ba70399266d8145630b22bcc34c0ec7f804d5746877a"
