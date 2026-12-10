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

# Confirmed from the official delta-rest-client v1.0.14 source (DeltaRestClient docstring).
DELTA_INDIA_REST_URLS: dict[str, str] = {
    "testnet": "https://cdn-ind.testnet.deltaex.org",
    "production": "https://api.india.delta.exchange",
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

    @property
    def delta_rest_url(self) -> str:
        return DELTA_INDIA_REST_URLS[self.delta_env.value]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
