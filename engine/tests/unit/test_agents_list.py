"""One agent list (engine/common/agents.py); the copies that cannot import it stay the same."""

import re
from pathlib import Path

from engine.common.agents import AGENTS, TRADING
from engine.scripts import deployer

ROOT = Path(__file__).resolve().parents[3]


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z_]+", text))


def test_the_deployer_checks_every_agent():
    assert list(deployer.AGENTS) == list(AGENTS)


def test_compose_has_a_service_per_agent_and_the_trading_profile_matches():
    compose = (ROOT / "infra/docker-compose.yml").read_text()
    services = set(re.findall(r"^  ([a-z_]+):\s*$", compose, re.M))
    assert set(AGENTS) <= services
    trading = {s for s, body in re.findall(r"^  ([a-z_]+):\n((?:    .*\n|\n)+)", compose, re.M)
               if re.search(r"profiles:\s*\[\s*trading\s*\]", body)}  # fmt: skip
    assert trading == set(TRADING)


def test_server_script_watches_and_stops_every_agent():
    sh = (ROOT / "scripts/server.sh").read_text()
    loop = re.search(r"for agent in ([a-z_ ]+); do", sh)
    assert loop and loop.group(1).split() and set(loop.group(1).split()) == set(AGENTS)
    down = re.search(r"\n  down\)\n(.*?);;", sh, re.S)
    assert down and set(AGENTS) - {"market_data"} <= _words(down.group(1))


def test_local_script_starts_every_agent():
    sh = (ROOT / "scripts/local.sh").read_text()
    trading = re.search(r"^TRADING=\(([^)]*)\)", sh, re.M)
    control = re.search(r"^CONTROL=\(([^)]*)\)", sh, re.M)
    assert trading and control
    assert set(trading.group(1).split()) == set(TRADING)
    started = {"market_data", *trading.group(1).split(), *control.group(1).split()} - {"api"}
    assert started == set(AGENTS)
