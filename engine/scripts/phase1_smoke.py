"""Phase 1 acceptance check: fetch products, tickers and wallet from Delta India TESTNET.

    uv run python -m engine.scripts.phase1_smoke

Uses the READ key (DELTA_READ_API_KEY / DELTA_READ_API_SECRET). Refuses to run against
production. Prints a summary; never prints keys or balances' raw payloads.
"""

from __future__ import annotations

import asyncio
import sys

from engine.common.config import DeltaEnv, get_settings
from engine.common.delta import DeltaClient
from engine.common.logging import setup_logging
from engine.common.products import ProductCache
from engine.common.secrets import KeyKind, MissingSecretError, load_delta_credentials


async def main() -> int:
    settings = get_settings()
    setup_logging(settings.log_level, "console")
    if settings.delta_env is not DeltaEnv.TESTNET:
        print("refusing: phase1_smoke only runs against testnet", file=sys.stderr)
        return 2

    try:
        creds = load_delta_credentials(settings, KeyKind.READ)
    except MissingSecretError as e:
        print(f"no read key configured ({e}); wallet check will be skipped", file=sys.stderr)
        creds = None

    ok = True
    async with DeltaClient.from_settings(settings, creds) as client:
        print(f"base url: {client.base_url}")

        cache = ProductCache()
        await cache.refresh(client)
        live = [s for s in cache.symbols() if cache.by_symbol(s).state in (None, "live")]
        print(f"[products] {len(cache)} products ({len(live)} live). sample: {live[:5]}")
        ok &= len(cache) > 0

        tickers = await client.get_tickers()
        print(f"[tickers]  {len(tickers)} tickers")
        ok &= len(tickers) > 0
        if live:
            t = await client.get_ticker(live[0])
            print(f"[ticker]   {live[0]} mark_price={t.get('mark_price')} close={t.get('close')}")

        if creds is not None:
            wallets = await client.get_wallet_balances()
            assets = [w.get("asset_symbol") or w.get("asset_id") for w in wallets]
            print(f"[wallet]   {len(wallets)} balances for assets {assets}")
        else:
            ok = False

    print("PHASE 1 SMOKE:", "PASS" if ok else "INCOMPLETE")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
