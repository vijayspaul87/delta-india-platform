"""Process configuration.

Rules enforced here (PLAN.md §0, §8):
- Testnet is the default. Production needs DELTA_ENV=production AND DELTA_ALLOW_PRODUCTION=true.
- Base URLs are fixed per environment and cannot be overridden to an arbitrary host.
"""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from engine.common import models

# Candle resolutions Delta India serves (REST history and WebSocket candlestick_<res>).
DELTA_CANDLE_RESOLUTIONS = ("1m", "3m", "5m", "15m", "30m", "1h", "2h", "4h", "6h", "1d", "1w")

# Confirmed from the official delta-rest-client v1.0.14 source (DeltaRestClient docstring).
DELTA_INDIA_REST_URLS: dict[str, str] = {
    "testnet": "https://cdn-ind.testnet.deltaex.org",
    "production": "https://api.india.delta.exchange",
}

# From docs.delta.exchange "Websocket Feed" (read 2026-12-10). Private channels (orders,
# positions, margins, user trades) need the private endpoint plus key-auth; market data uses
# the public endpoint.
DELTA_INDIA_WS_URLS: dict[str, dict[str, str]] = {
    "testnet": {
        "public": "wss://socket-ind-pub.testnet.deltaex.org",
        "private": "wss://socket-ind.testnet.deltaex.org",
    },
    "production": {
        "public": "wss://public-socket.india.delta.exchange",
        "private": "wss://socket.india.delta.exchange",
    },
}


class DeltaEnv(StrEnum):
    TESTNET = "testnet"
    PRODUCTION = "production"


class AgentRole(StrEnum):
    MARKET_DATA = "market_data"
    STRATEGY_RUNNER = "strategy_runner"
    ALLOCATOR = "allocator"
    RISK = "risk"
    EXECUTION = "execution"
    RECONCILIATION = "reconciliation"
    ALERTS = "alerts"
    METRICS = "metrics"
    NEWS = "news"
    SETUPS = "setups"
    REVIEWER = "reviewer"
    JARVIS = "jarvis"
    API = "api"
    SCRIPT = "script"


class ProductionNotAllowedError(RuntimeError):
    pass


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    delta_env: DeltaEnv = DeltaEnv.TESTNET
    delta_allow_production: bool = False
    agent_role: AgentRole = AgentRole.SCRIPT

    secrets_backend: Literal["env", "aws"] = "env"
    aws_region: str = "ap-south-1"  # Mumbai: Delta India whitelists Indian IPs only
    # Secrets Manager secret *names* (not values), one per key role.
    # Each secret's value is JSON: {"api_key": "...", "api_secret": "..."}.
    aws_secret_read_key: str = "delta/testnet/read"  # noqa: S105 - a name, not a secret
    aws_secret_trade_key: str = "delta/testnet/trade"  # noqa: S105 - a name, not a secret

    log_level: str = "INFO"
    log_format: Literal["json", "console"] = "json"

    http_timeout_s: float = Field(default=6.0, gt=0)
    user_agent: str = "delta-india-platform/0.1"

    # Market Data agent (comma-separated lists)
    md_symbols: str = "BTCUSD,ETHUSD,XAUTUSD"  # XAUTUSD: Tether Gold perpetual (0.001 XAUT)
    # Symbols the auto-trading bot and the strategies trade (paper or live); charts, alerts and
    # manual orders still cover every MD_SYMBOLS symbol.
    trade_symbols: str = "BTCUSD"
    # Manual-trading ideas: OB zones signals on these candles (minutes) for the trade symbols,
    # posted to the alerts with entry, stop and 2R / 4R targets; 0 = no alerts.
    ob_signal_minutes: int = Field(default=7, ge=0, le=60)
    # Symbols those signal alerts watch, each the same way (empty = every MD_SYMBOLS symbol);
    # the bot still trades only TRADE_SYMBOLS
    signal_symbols: str = ""
    # Paper trades (bot paper mode, simulated strategy paper trades) use this many contracts
    # instead of sizing by risk; 0 = size by risk like live. Live trades are never affected.
    paper_contracts: int = Field(default=1000, ge=0, le=100_000)
    md_candle_resolutions: str = "1m,5m,1h"
    md_mark_candles: bool = True
    md_book_snapshot_interval_s: float = Field(default=10.0, gt=0)
    md_book_snapshot_depth: int = Field(default=20, gt=0, le=500)
    md_candle_verify_interval_s: float = Field(default=60.0, gt=0)
    md_backfill_on_start_hours: int = Field(default=24, ge=0)
    md_private_feed: bool = True

    # Phase 3: trading
    exec_heartbeat_ttl_ms: int = Field(default=30_000, ge=5_000)  # Delta dead-man TTL
    exec_local_deadman_s: float = Field(default=30.0, gt=0)  # bus lost this long -> cancel all
    recon_interval_s: float = Field(default=5.0, gt=0)
    recon_mismatch_alert_after: int = Field(default=2, ge=1)  # consecutive position mismatches
    recon_mismatch_kill_after: int = Field(default=6, ge=1)  # ... before the kill switch fires

    # Phase 4: control API
    api_origin: str = "http://localhost:8000"  # browser origin (scheme://host[:port]) for WebAuthn
    api_rp_id: str = "localhost"  # WebAuthn relying party id = the domain, no scheme/port
    api_cookie_secure: bool = True  # browsers and curl treat http://localhost as secure
    api_session_idle_min: int = Field(default=60, ge=1)  # no click or key this long -> lock
    api_session_max_h: int = Field(default=12, ge=1)
    api_refresh_days: int = Field(default=7, ge=1)
    api_stepup_min: int = Field(default=5, ge=1)
    api_order_rate_per_min: int = Field(default=10, ge=1)
    api_stepup_order_notional: float = Field(default=2000.0, gt=0)  # USD; above -> step-up
    api_login_max_failures: int = Field(default=5, ge=1)  # per 15 min per user and per IP
    api_trust_cf_ip_header: bool = False  # True behind Cloudflare Tunnel: use CF-Connecting-IP
    # Inbound webhooks (TradingView alerts). TradingView sends only from these addresses
    # (its help page "How to configure webhook alerts"); "any" turns the check off for a
    # local curl test. Behind the tunnel this needs API_TRUST_CF_IP_HEADER=true.
    webhook_allowed_ips: str = "52.89.214.238,34.212.75.30,54.218.53.128,52.32.178.7"
    webhook_rate_per_min: int = Field(default=10, ge=1)  # accepted orders per webhook
    # Phase 5: built web app (web/dist); empty = <repo>/web/dist
    web_dist_dir: str = ""

    # Phase 4: alerts (all optional; a channel without credentials is skipped and logged)
    mattermost_webhook_url: str = ""  # incoming webhook; Slack-compatible URLs also work
    # Mattermost's own address (https://chat.<domain>): alerts get a chart picture; empty = none
    mattermost_site_url: str = ""
    mattermost_command_token: str = ""  # slash command token(s), comma-separated (API only)
    # TradeArena user whose authenticator code confirms orders placed from Mattermost
    mattermost_trader: str = ""
    # Mattermost user names or user ids (comma-separated) whose slash commands and alert buttons
    # are accepted; empty = anyone on the team who can post in the channel (the old behaviour)
    mattermost_allowed_users: str = ""
    mattermost_internal_url: str = "http://mattermost:8065"
    api_internal_url: str = "http://api:8000"
    setups_per_hour: int = Field(default=4, ge=0)  # auto-posted entry setups; 0 = off
    # Grafana (monitoring profile): the address you open, and the one the API checks
    grafana_root_url: str = "http://localhost:3000"
    grafana_internal_url: str = "http://grafana:3000"
    # Trade monitor (engine/agents/setups/monitor.py): position / order updates to Mattermost
    watch_enabled: bool = True
    watch_status_min: int = Field(default=30, ge=0)  # status note per open position; 0 = off
    ntfy_url: str = "https://ntfy.sh"  # or your self-hosted ntfy server
    ntfy_topic: str = ""  # long random name: python -m api.admin ntfy-topic
    ntfy_token: str = ""  # optional access token (reserved or self-hosted topics)
    healthchecks_url: str = ""  # e.g. https://hc-ping.com/<uuid>
    vapid_private_key: str = ""  # Web Push; generate with: python -m api.admin vapid
    vapid_public_key: str = ""
    vapid_subject: str = "mailto:admin@localhost"
    alert_agent_down_s: int = Field(default=60, ge=15)
    # One message per event: an alert Jarvis comments on (a bot trade opening, a chart level,
    # your position) waits up to this long for Jarvis's view and goes out once, with it.
    # 0 = send at once and post Jarvis's view separately (two messages, as before).
    alert_jarvis_wait_s: int = Field(default=90, ge=0, le=600)
    # Daily summary to the phone at this UTC time (HH:MM; "" = off). 15:30 UTC = 21:00 IST.
    alert_daily_summary_utc: str = "15:30"
    # AI analyst (Mattermost /ask): read-only market and account analysis by Claude. The key
    # lives only in the API container; empty = off. Daily cap guards the API bill.
    anthropic_api_key: str = ""
    # Or the owner's Claude subscription through `claude -p` (engine/common/claudecli.py) for
    # the one-shot calls (reviews, analyst, market journal, screen reader, translations):
    # "auto" = the subscription when CLAUDE_CODE_OAUTH_TOKEN is set (from `claude setup-token`),
    # else the API key; "cli" / "api" to force one. With both, a failed claude -p call goes to
    # the API. Jarvis runs on it too (its tools served by engine/jarvis/mcpserver.py).
    ai_backend: Literal["auto", "cli", "api"] = "auto"
    claude_code_oauth_token: str = ""
    claude_cli_path: str = "claude"
    claude_cli_timeout_s: float = Field(default=180.0, gt=0, le=900)
    # off (default): a failed subscription call is an error, never a silent API bill
    ai_cli_fallback_api: bool = False
    # The models: each task's setting. The names, prices and what stands in for a model that is
    # gone: engine/common/models.py.
    ai_model: str = models.OPUS
    ai_effort: str = "medium"
    ai_daily_limit: int = 40
    # AI trade review (engine/agents/reviewer): every trade analysed at open and close, kept
    # in the journal; a weekly digest of what to change. Same key; empty = off.
    ai_review_enabled: bool = True
    ai_review_effort: str = "low"
    ai_review_daily_limit: int = Field(default=60, ge=0)  # reviews a day (the API bill)
    # Market journal: the analyst is asked the same questions every few minutes per symbol and
    # its calls are graded afterwards (engine/analysis/marketjournal.py). The API bill: ~96
    # check-ins a day per symbol at 15 min; raise the minutes or set a cheaper model to cut it.
    ai_checkin_enabled: bool = True
    ai_checkin_minutes: int = Field(default=10, ge=5, le=240)  # owner, 2026-12-23
    ai_checkin_symbols: str = "BTCUSD,XAUTUSD"
    ai_checkin_daily_limit: int = Field(default=300, ge=0)
    ai_checkin_effort: str = "low"
    ai_checkin_model: str = models.SONNET  # owner chose Sonnet; "" = AI_MODEL
    # Jarvis (engine/jarvis, docs/JARVIS.md): the operator agent. Wakes on events, thinks with
    # Claude + tools inside a tier table (read / safe), never places orders. Budget in USD a day.
    jarvis_enabled: bool = True
    jarvis_model: str = models.SONNET  # routine thoughts
    jarvis_deep_model: str = models.OPUS  # live money, daily plan and report
    # The owner's questions (app, Mattermost): Sonnet answers them at about half Opus's price,
    # nearly as well (owner's choice); "" = JARVIS_DEEP_MODEL.
    jarvis_ask_model: str = models.SONNET
    jarvis_screen_ai: bool = True  # odd wording for a screen: one tiny call to read it
    jarvis_screen_model: str = models.HAIKU
    jarvis_daily_usd: float = Field(default=3.0, ge=0)
    jarvis_max_rounds: int = Field(default=12, ge=1, le=40)
    jarvis_max_minutes: float = Field(default=3.0, gt=0, le=30)
    jarvis_cooldown_min: int = Field(default=20, ge=0)  # per trigger type
    jarvis_plan_utc: str = "03:00"  # morning plan (08:30 IST); "" = off
    jarvis_report_utc: str = "18:00"  # evening report + learning checks (23:30 IST); "" = off
    # chart watch (rules, no AI; wakes Jarvis): gold moves, strong key levels, regime changes
    jarvis_watch: bool = True
    jarvis_gold_move_pct: float = Field(default=0.6, ge=0)  # |change| in 15 min; 0 = off
    jarvis_level_pad_pct: float = Field(default=0.1, ge=0)  # "at a level": zone +- this %
    jarvis_setup_review: bool = True  # a second opinion on every bot trade that opens
    # Jarvis's own PAPER book (stage 1 of trading: earn a record; never real orders)
    jarvis_positions: bool = True  # check / watch the owner's own positions (heads-ups)
    jarvis_paper: bool = True
    jarvis_paper_risk_usd: float = Field(default=5.0, gt=0, le=100)
    jarvis_paper_max_day: int = Field(default=4, ge=0, le=20)  # per symbol per UTC day
    # Deploy flow (engine/jarvis/codeflow.py): a fine-grained GitHub token for THIS repository
    # only (Issues, Pull requests, Contents: read and write; Actions, Checks: read), in the API
    # container only. Empty = the flow is off (changes can still be drafted).
    jarvis_github_token: str = ""
    jarvis_github_repo: str = ""  # owner/name, e.g. vijayspaul87/delta-india-platform
    jarvis_code_poll_s: int = Field(default=60, ge=15)
    ai_review_digest_utc: str = "19:00"  # daily digest of the last 7 days (HH:MM UTC); "" = off
    # Weekly performance report: day (mon..sun, "" = off), sent at the daily summary's time.
    alert_weekly_report_day: str = "sun"

    # World-events feed (engine/agents/news): "Name|https://url,..."; empty = the defaults.
    news_feeds: str = ""
    news_poll_s: int = Field(default=300, ge=60)
    news_alerts_per_hour: int = Field(default=6, ge=0)  # 0 = Dashboard only, no alerts
    # headlines scoring at least this are critical: Dashboard, Mattermost, app pop-up
    news_critical_score: int = Field(default=8, ge=1)
    # Economic calendar (US CPI, FOMC, NFP ...): alerts 30 min / 5 min before and at release.
    econ_calendar_url: str = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"  # "" = off
    # BTC fast-move alert: |change| >= this % within btc_move_minutes (0 = off).
    btc_move_pct: float = Field(default=1.0, ge=0)
    btc_move_minutes: int = Field(default=15, ge=1, le=240)
    # Optional own Mattermost channel for BTC alerts (econ.event, btc.move); "" = main channel.
    mattermost_btc_webhook_url: str = ""
    # Or just a channel name (its URL name, e.g. "btcupdates") for the same alerts, sent through
    # the main webhook; the webhook must not be locked to its channel.
    mattermost_btc_channel: str = ""
    # Own channel for the near-miss trade ideas ("enter at your own risk"): an incoming webhook
    # made for it and / or its channel name (sent as the post's channel; the webhook must then
    # not be locked to another channel). Full OB ideas go with the BTC alerts.
    mattermost_ideas_webhook_url: str = ""
    mattermost_ideas_channel: str = ""

    redis_url: str = "redis://localhost:6379/0"
    postgres_dsn: str = "postgresql://delta@localhost:5432/delta"

    @model_validator(mode="after")
    def _guard_production(self) -> Settings:
        if self.delta_env is DeltaEnv.PRODUCTION and not self.delta_allow_production:
            raise ProductionNotAllowedError(
                "DELTA_ENV=production requires DELTA_ALLOW_PRODUCTION=true. "
                "Production stays disabled until Phase 6 sign-off (PLAN.md §0)."
            )
        return self

    @staticmethod
    def _csv(v: str) -> list[str]:
        return [x.strip() for x in v.split(",") if x.strip()]

    @property
    def md_symbol_list(self) -> list[str]:
        return self._csv(self.md_symbols)

    @property
    def trade_symbol_list(self) -> list[str]:
        """Symbols the bot and the strategies may trade (paper or live)."""
        return self._csv(self.trade_symbols)

    @property
    def signal_symbol_list(self) -> list[str]:
        """Symbols the signal alerts watch: SIGNAL_SYMBOLS, else every market data symbol."""
        return self._csv(self.signal_symbols) or self.md_symbol_list

    @property
    def md_resolution_list(self) -> list[str]:
        """Candle resolutions to record: only those Delta offers (others, e.g. a typo or
        10m, are dropped and reported by md_resolution_rejected; the chart builds such
        timeframes from smaller stored candles)."""
        return [r for r in self._csv(self.md_candle_resolutions) if r in DELTA_CANDLE_RESOLUTIONS]

    @property
    def md_resolution_rejected(self) -> list[str]:
        return [
            r for r in self._csv(self.md_candle_resolutions) if r not in DELTA_CANDLE_RESOLUTIONS
        ]

    @property
    def delta_rest_url(self) -> str:
        return DELTA_INDIA_REST_URLS[self.delta_env.value]

    @property
    def delta_ws_public_url(self) -> str:
        return DELTA_INDIA_WS_URLS[self.delta_env.value]["public"]

    @property
    def delta_ws_private_url(self) -> str:
        return DELTA_INDIA_WS_URLS[self.delta_env.value]["private"]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
