import httpx
import pytest
import respx

from engine.common import jsonx
from engine.common.clock import FakeClock
from engine.common.delta import (
    AuthRequiredError,
    DeltaAPIError,
    DeltaClient,
    ForbiddenEndpointError,
    RateLimitedError,
    TradePermissionError,
)
from engine.common.delta.signing import sign
from engine.common.ratelimit import RateLimitConfig, WeightedRateLimiter
from engine.common.secrets import DeltaCredentials, KeyKind

BASE = "https://cdn-ind.testnet.deltaex.org"
READ = DeltaCredentials(KeyKind.READ, "readkey", "readsecret")
TRADE = DeltaCredentials(KeyKind.TRADE, "tradekey", "tradesecret")


def ok(result, **meta):
    return httpx.Response(200, json={"success": True, "result": result, "meta": meta})


def make(creds=None):
    clock = FakeClock(start=1_700_000_000.4)
    lim = WeightedRateLimiter(RateLimitConfig(1000, 300, 1, verified=True), clock)
    return DeltaClient(BASE, creds, limiter=lim, clock=clock, backoff_base_s=0.1), clock


@respx.mock
async def test_public_get_unsigned():
    route = respx.get(f"{BASE}/v2/tickers").mock(return_value=ok([{"symbol": "BTCUSD"}]))
    client, _ = make()
    assert await client.get_tickers() == [{"symbol": "BTCUSD"}]
    req = route.calls.last.request
    assert "signature" not in req.headers and "api-key" not in req.headers
    assert req.headers["user-agent"].startswith("delta-india-platform")


@respx.mock
async def test_signed_get_signature_matches_sent_request():
    route = respx.get(url__startswith=f"{BASE}/v2/wallet/balances").mock(return_value=ok([]))
    client, _ = make(READ)
    await client.request("GET", "/v2/wallet/balances", query={"a": "x y", "b": 2}, auth=True)
    req = route.calls.last.request
    assert req.url.raw_path.decode() == "/v2/wallet/balances?a=x+y&b=2"
    assert req.headers["api-key"] == "readkey"
    assert req.headers["timestamp"] == "1700000000"
    expected = sign("readsecret", "GET", "1700000000", "/v2/wallet/balances", "?a=x+y&b=2", "")
    assert req.headers["signature"] == expected


@respx.mock
async def test_signed_post_body_bytes_are_what_was_signed():
    route = respx.post(f"{BASE}/v2/orders").mock(return_value=ok({"id": 1}))
    client, _ = make(TRADE)
    body = {"product_id": 27, "size": 1, "side": "buy"}
    await client.request("POST", "/v2/orders", body=body, auth=True)
    req = route.calls.last.request
    sent = req.content.decode()
    assert sent == '{"product_id":27,"size":1,"side":"buy"}'
    assert req.headers["signature"] == sign(
        "tradesecret", "POST", "1700000000", "/v2/orders", "", sent
    )


async def test_withdrawals_always_refused():
    client, _ = make(TRADE)
    for path in ("/v2/wallet/withdrawals", "/v2/Withdraw", "/v2/wallet/withdrawal/create"):
        with pytest.raises(ForbiddenEndpointError):
            await client.request("POST", path, body={}, auth=True)
        with pytest.raises(ForbiddenEndpointError):
            await client.request("GET", path, auth=True)


async def test_mutations_need_trade_key():
    for creds in (None, READ):
        client, _ = make(creds)
        for method in ("POST", "PUT", "DELETE", "PATCH"):
            with pytest.raises(TradePermissionError):
                await client.request(method, "/v2/orders", body={}, auth=True)


async def test_auth_without_creds():
    client, _ = make()
    with pytest.raises(AuthRequiredError):
        await client.get_wallet_balances()


@respx.mock
async def test_get_retries_on_5xx_then_succeeds():
    route = respx.get(f"{BASE}/v2/products").mock(
        side_effect=[httpx.Response(502), httpx.Response(503), ok([{"id": 1, "symbol": "X"}])]
    )
    client, clock = make()
    assert await client.get_products() == [{"id": 1, "symbol": "X"}]
    assert route.call_count == 3
    assert clock.sleeps == [0.1, 0.2]


@respx.mock
async def test_get_retries_on_transport_error():
    route = respx.get(f"{BASE}/v2/tickers").mock(side_effect=[httpx.ConnectError("boom"), ok([])])
    client, _ = make()
    assert await client.get_tickers() == []
    assert route.call_count == 2


@respx.mock
async def test_post_is_never_retried():
    route = respx.post(f"{BASE}/v2/orders").mock(return_value=httpx.Response(503))
    client, _ = make(TRADE)
    with pytest.raises(DeltaAPIError):
        await client.request("POST", "/v2/orders", body={"x": 1}, auth=True)
    assert route.call_count == 1


@respx.mock
async def test_post_transport_error_not_retried():
    route = respx.post(f"{BASE}/v2/orders").mock(side_effect=httpx.ConnectError("boom"))
    client, _ = make(TRADE)
    with pytest.raises(httpx.ConnectError):
        await client.request("POST", "/v2/orders", body={"x": 1}, auth=True)
    assert route.call_count == 1


@respx.mock
async def test_429_blocks_limiter_and_eventually_raises():
    respx.get(f"{BASE}/v2/tickers").mock(
        return_value=httpx.Response(429, json={"success": False, "error": {"code": "rate"}})
    )
    client, _ = make()
    with pytest.raises(RateLimitedError):
        await client.get_tickers()


@respx.mock
async def test_error_envelope_raises():
    respx.get(f"{BASE}/v2/tickers/NOPE").mock(
        return_value=httpx.Response(
            404, content=jsonx.dumps({"success": False, "error": {"code": "not_found"}})
        )
    )
    client, _ = make()
    with pytest.raises(DeltaAPIError) as ei:
        await client.get_ticker("NOPE")
    assert ei.value.status == 404 and ei.value.error == {"code": "not_found"}


@respx.mock
async def test_success_false_with_200_raises():
    respx.get(f"{BASE}/v2/tickers").mock(
        return_value=httpx.Response(200, json={"success": False, "error": {"code": "x"}})
    )
    client, _ = make()
    with pytest.raises(DeltaAPIError):
        await client.get_tickers()


@respx.mock
async def test_non_json_response():
    respx.get(f"{BASE}/v2/tickers").mock(return_value=httpx.Response(502, text="<html>"))
    client, _ = make()
    client._max_get_retries = 0
    with pytest.raises(DeltaAPIError) as ei:
        await client.get_tickers()
    assert ei.value.error == {"code": "non_json_response"}


@respx.mock
async def test_429_honours_rate_limit_reset_header():
    route = respx.get(f"{BASE}/v2/tickers").mock(
        side_effect=[
            httpx.Response(429, headers={"X-RATE-LIMIT-RESET": "4000"}, json={"success": False}),
            ok([]),
        ]
    )
    client, clock = make()
    assert await client.get_tickers() == []
    assert route.call_count == 2
    assert clock.monotonic() == pytest.approx(4.1)


@respx.mock
async def test_paginate_follows_after_cursor():
    route = respx.get(url__startswith=f"{BASE}/v2/products").mock(
        side_effect=[
            httpx.Response(
                200, json={"success": True, "result": [{"id": 1}], "meta": {"after": "c1"}}
            ),
            httpx.Response(
                200, json={"success": True, "result": [{"id": 2}], "meta": {"after": None}}
            ),
        ]
    )
    client, _ = make()
    assert await client.get_products() == [{"id": 1}, {"id": 2}]
    assert route.calls[1].request.url.params["after"] == "c1"
    assert route.calls[0].request.url.params["page_size"] == "100"


@respx.mock
async def test_get_candles_query():
    route = respx.get(url__startswith=f"{BASE}/v2/history/candles").mock(return_value=ok([]))
    client, _ = make()
    await client.get_candles("BTCUSD", "1m", 100, 200)
    p = route.calls.last.request.url.params
    assert (p["symbol"], p["resolution"], p["start"], p["end"]) == ("BTCUSD", "1m", "100", "200")
