import pytest

from engine.common.config import (
    DELTA_INDIA_REST_URLS,
    AgentRole,
    DeltaEnv,
    ProductionNotAllowedError,
    Settings,
)
from engine.common.secrets import (
    EnvSecrets,
    KeyKind,
    MissingSecretError,
    SecretAccessDeniedError,
    load_delta_credentials,
)

ENV = {
    "DELTA_READ_API_KEY": "readkey123456",
    "DELTA_READ_API_SECRET": "readsecret123456",
    "DELTA_TRADE_API_KEY": "tradekey123456",
    "DELTA_TRADE_API_SECRET": "tradesecret123456",
}


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)  # no stray .env
    for k in ("DELTA_ENV", "DELTA_ALLOW_PRODUCTION", "AGENT_ROLE"):
        monkeypatch.delenv(k, raising=False)


def test_default_is_testnet():
    s = Settings()
    assert s.delta_env is DeltaEnv.TESTNET
    assert s.delta_rest_url == "https://cdn-ind.testnet.deltaex.org"


def test_production_blocked_without_explicit_allow():
    with pytest.raises(ProductionNotAllowedError):
        Settings(delta_env="production")


def test_production_url_when_allowed():
    s = Settings(delta_env="production", delta_allow_production=True)
    assert s.delta_rest_url == DELTA_INDIA_REST_URLS["production"]
    assert "india" in s.delta_rest_url


def test_only_execution_may_load_trade_key():
    backend = EnvSecrets(ENV)
    for role in AgentRole:
        s = Settings(agent_role=role)
        if role is AgentRole.EXECUTION:
            c = load_delta_credentials(s, KeyKind.TRADE, backend)
            assert c.api_key == "tradekey123456"
        else:
            with pytest.raises(SecretAccessDeniedError):
                load_delta_credentials(s, KeyKind.TRADE, backend)


def test_read_key_available_to_any_role():
    c = load_delta_credentials(Settings(agent_role="market_data"), KeyKind.READ, EnvSecrets(ENV))
    assert c.kind is KeyKind.READ


def test_missing_secret():
    with pytest.raises(MissingSecretError):
        EnvSecrets({}).get_delta_credentials(KeyKind.READ)


def test_credentials_repr_hides_secret():
    c = EnvSecrets(ENV).get_delta_credentials(KeyKind.READ)
    assert "readsecret" not in repr(c)
    assert "readkey123456" not in repr(c)
