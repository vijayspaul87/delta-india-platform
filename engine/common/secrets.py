"""Secrets loading.

- `env` backend: local dev only, reads from process env / git-ignored .env.
- `aws` backend: AWS Secrets Manager via the instance IAM role (no AWS keys on disk).

Key separation (PLAN.md §0, §8): the trade key is only ever returned to the Execution agent.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol

from engine.common.config import AgentRole, Settings
from engine.common.logging import register_secret


class KeyKind(StrEnum):
    READ = "read"
    TRADE = "trade"


class SecretAccessDeniedError(PermissionError):
    pass


class MissingSecretError(LookupError):
    pass


@dataclass(frozen=True)
class DeltaCredentials:
    kind: KeyKind
    api_key: str
    api_secret: str = field(repr=False)

    def __repr__(self) -> str:
        return f"DeltaCredentials(kind={self.kind.value}, api_key=***{self.api_key[-4:]})"


class SecretsBackend(Protocol):
    def get_delta_credentials(self, kind: KeyKind) -> DeltaCredentials: ...


class EnvSecrets:
    def __init__(self, environ: dict[str, str] | None = None) -> None:
        self._env = environ if environ is not None else _load_env_with_dotenv()

    def get_delta_credentials(self, kind: KeyKind) -> DeltaCredentials:
        prefix = f"DELTA_{kind.value.upper()}_"
        key = self._env.get(prefix + "API_KEY", "").strip()
        secret = self._env.get(prefix + "API_SECRET", "").strip()
        if not key or not secret:
            raise MissingSecretError(f"{prefix}API_KEY / {prefix}API_SECRET not set")
        return DeltaCredentials(kind=kind, api_key=key, api_secret=secret)


class AwsSecrets:
    def __init__(self, settings: Settings) -> None:
        import boto3  # optional dependency: pip install .[aws]

        self._client = boto3.client("secretsmanager", region_name=settings.aws_region)
        self._names = {
            KeyKind.READ: settings.aws_secret_read_key,
            KeyKind.TRADE: settings.aws_secret_trade_key,
        }

    def get_delta_credentials(self, kind: KeyKind) -> DeltaCredentials:
        resp = self._client.get_secret_value(SecretId=self._names[kind])
        data = json.loads(resp["SecretString"])
        try:
            return DeltaCredentials(
                kind=kind, api_key=data["api_key"], api_secret=data["api_secret"]
            )
        except KeyError as e:
            raise MissingSecretError(f"secret {self._names[kind]} missing field {e}") from e


def _load_env_with_dotenv() -> dict[str, str]:
    env = dict(os.environ)
    path = ".env"
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as fh:
            for raw in fh:
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                env.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    return env


def make_backend(settings: Settings) -> SecretsBackend:
    if settings.secrets_backend == "aws":
        return AwsSecrets(settings)
    return EnvSecrets()


def load_delta_credentials(
    settings: Settings, kind: KeyKind, backend: SecretsBackend | None = None
) -> DeltaCredentials:
    """Load exchange credentials, enforcing that only the Execution agent gets the trade key."""
    if kind is KeyKind.TRADE and settings.agent_role is not AgentRole.EXECUTION:
        raise SecretAccessDeniedError(
            f"role {settings.agent_role.value!r} may not load the trade key; only 'execution' may"
        )
    creds = (backend or make_backend(settings)).get_delta_credentials(kind)
    register_secret(creds.api_key)
    register_secret(creds.api_secret)
    return creds
